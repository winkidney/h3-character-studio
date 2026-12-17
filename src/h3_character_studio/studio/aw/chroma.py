"""Shared chroma safety before alpha removal or palette mapping.

No model inference, generic erosion, per-frame color palettes or art approval.
Thresholds derive from the inspected jade-traveler composite recovery workflow.
"""
from pathlib import Path
import json
import re

import numpy as np
from PIL import Image

from .errors import ChromaError, VERSION, ERROR_CODES

DEFAULT_MAX_EDGE_FIT_ERROR = .04
MAX_EDGE_FIT_ERROR = 3.0  # Squared Euclidean residual in normalized RGB.


def edge_fit_limit(value=DEFAULT_MAX_EDGE_FIT_ERROR):
    if type(value) not in (int, float) or not 0 <= value <= MAX_EDGE_FIT_ERROR:
        raise ValueError('Maximum edge fit error must be a finite number from 0 to 3')
    return float(value)


def background(value):
    if value == 'auto':
        return value
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise ValueError('background must be auto or #RRGGBB')
    return value.lower()


def normalized(rgb):
    value=np.asarray(rgb)
    integer=value.dtype.kind in 'uib'
    value=value.astype(np.float64)
    return value/255 if integer or value.max(initial=0)>1 else value


def hsv(rgb):
    value=normalized(rgb)
    hi,lo=value.max(axis=-1),value.min(axis=-1)
    delta=hi-lo
    hue=np.zeros_like(hi)
    for channel,shift in [(0,0),(1,2),(2,4)]:
        selected=(delta>0)&(value[...,channel]==hi)
        a,b=(channel+1)%3,(channel+2)%3
        hue[selected]=((value[...,a]-value[...,b])[selected]/delta[selected]+shift)%6
    return hue*60,np.divide(delta,hi,out=np.zeros_like(hi),where=hi>0),hi


def key_pixels(rgb, key, *, hue_degrees=24, saturation=.30, minimum_value=.045):
    h,s,v=hsv(rgb)
    target=float(hsv(np.asarray(key).reshape(1,3))[0][0])
    distance=np.abs(h-target);distance=np.minimum(distance,360-distance)
    return (distance<=hue_degrees)&(s>=saturation)&(v>=minimum_value)


def nominal(rgb):
    h,s,v=hsv(np.asarray(rgb).reshape(1,3))
    if s[0]<.65 or v[0]<.5:
        return None
    for key in ([255,0,255],[0,255,0]):
        if key_pixels(np.asarray(rgb).reshape(1,3),key,hue_degrees=35).any():
            return key
    return None


def configured_key(value):
    value=background(value)
    return None if value=='auto' else nominal([int(value[i:i+2],16) for i in (1,3,5)])


def validate_palette(palette, key, *, stage='input', frame=None):
    colors=np.asarray(palette)
    if colors.size==0 or colors.ndim!=2 or colors.shape[1]!=3:
        raise ChromaError('foreground_reference_required','Provide a reliable character palette before background removal',stage=stage,frame=frame)
    if key is not None:
        collisions=colors[key_pixels(colors,key,hue_degrees=35)]
        if len(collisions):
            raise ChromaError('background_palette_conflict',
                'Character palette overlaps the background; choose a different background',
                stage=stage,frame=frame,details={'background_rgb':key,'conflict_colors':collisions.astype(int).tolist()})


def master_colors(master):
    if master.mode!='RGBA':
        raise ChromaError('foreground_reference_required','Provide an RGBA foreground master or an explicit character palette',stage='input')
    pixels=np.asarray(master)
    visible=pixels[...,3]>=128
    if not visible.any():
        raise ChromaError('foreground_reference_required','Master has no confirmed visible foreground',stage='input')
    return np.unique(pixels[visible,:3],axis=0).tolist()


def validate_fixed_palette(palette, value, tolerance):
    """Fixed RGB keying must also protect non-magenta/green character colors."""
    value=background(value)
    if value=='auto':raise ValueError('Fixed keying needs an explicit background')
    key=np.array([int(value[i:i+2],16) for i in (1,3,5)])
    colors=np.asarray(palette,dtype=np.int64)
    validate_palette(colors,None)
    selected=np.max(np.abs(colors-key),axis=1)<=tolerance
    if selected.any():
        raise ChromaError('background_palette_conflict','Character palette overlaps the fixed background tolerance; choose a different background',
                          stage='input',details={'background_rgb':key.tolist(),'conflict_colors':colors[selected].tolist(),'tolerance':tolerance})


def preflight(master, palette, value):
    key=configured_key(value)
    if key is not None:
        if master is not None and master.mode=='RGBA':
            validate_palette(master_colors(master),key)
        validate_palette(palette if palette else master_colors(master),key)
    return {'algorithm_version':VERSION,'background':background(value)}


class Guard:
    def __init__(self, value='auto', palette=(), *, max_edge_fit_error=DEFAULT_MAX_EDGE_FIT_ERROR):
        self.background=background(value)
        self.palette=np.asarray(palette)
        self.key=configured_key(value)
        self.resolved=False
        self.max_edge_fit_error=edge_fit_limit(max_edge_fit_error)
        validate_palette(palette,self.key)

    def inspect(self, image, frame=None):
        rgb=np.asarray(image.convert('RGB'))
        border=np.concatenate([rgb[0],rgb[-1],rgb[:,0],rgb[:,-1]])
        actual=np.median(border,axis=0).round().astype(int).tolist()
        detected=nominal(actual)
        if not self.resolved:
            if self.background=='auto':self.key=detected
            self.resolved=True
        if self.key is None:
            if self.background=='auto' and detected is not None:
                raise ChromaError('background_changed','Sequence background changed; keep one verified background',frame=frame)
            return {'algorithm_version':VERSION,'mode':'neural-only','background_prior_verified':False}
        if detected != self.key:
            raise ChromaError('background_changed','Frame does not match the frozen sequence background',frame=frame,details={'expected_rgb':self.key,'observed_rgb':actual})
        if key_pixels(border,self.key,hue_degrees=35).mean()<.98:
            raise ChromaError('background_unverified','Chroma background is not uniform at the canvas boundary',frame=frame)
        validate_palette(self.palette,self.key,stage='processing',frame=frame)
        return {'algorithm_version':VERSION,'mode':'neural-plus-verified-chroma','background_prior_verified':True,
                'background_rgb':actual,'detection_rgb':self.key,'no_blanket_erosion':True,
                'max_edge_fit_error':self.max_edge_fit_error}

    def mask(self, image, alpha, frame=None):
        report=self.inspect(image,frame)
        result=np.asarray(alpha,np.float64).copy()
        if self.key is not None:
            # Strong key chroma is background. Weaker mixed edge colors retain
            # fractional coverage until composite fitting, so a skin/key mix is
            # not deleted merely because its hue approaches the key.
            reject=key_pixels(np.asarray(image.convert('RGB')),self.key,hue_degrees=35,saturation=.65)
            report['removed_background_pixels']=int(((result>=.5)&reject).sum())
            result[reject]=0
        return result,report

    def recover(self, image, alpha, foreground, report, frame=None):
        if self.key is None:return np.asarray(foreground).copy(),np.asarray(alpha).copy(),report
        fg,a,stats=recover_edges(image,alpha,foreground,key=self.key,actual=report['background_rgb'],
                                 palette=self.palette,frame=frame,max_edge_fit_error=self.max_edge_fit_error)
        return fg,a,{**report,**stats}

    def validate(self, image, alpha, foreground, frame=None, *, threshold=.5):
        visible=np.asarray(alpha)>=threshold
        report={'opaque_pixels':int(visible.sum()),'checked_before_palette':True}
        if self.key is not None:
            raw_bad=key_pixels(np.asarray(image.convert('RGB')),self.key,hue_degrees=35,saturation=.65)&visible
            fg_bad=key_pixels(foreground,self.key,saturation=.08)&visible
            report.update(raw_background_in_foreground=int(raw_bad.sum()),recovered_key_spill_pixels=int(fg_bad.sum()))
            if raw_bad.any() or fg_bad.any():
                ys,xs=np.where(raw_bad|fg_bad)
                raise ChromaError('foreground_contamination','Background survived foreground extraction before palette mapping',frame=frame,
                                  details={**report,'pixels':[[int(x),int(y)] for y,x in zip(ys[:64],xs[:64])]})
        return report


def recover_edges(image, alpha, foreground, *, key, actual, palette, frame=None,
                  max_edge_fit_error=DEFAULT_MAX_EDGE_FIT_ERROR):
    rgb=normalized(np.asarray(image.convert('RGB')))
    fg=normalized(foreground).copy();a=np.asarray(alpha,np.float64).copy()
    colors=normalized(palette);bg=np.asarray(actual,np.float64)/255
    raw_spill=key_pixels(rgb,key,hue_degrees=35,saturation=.06,minimum_value=.03)
    opaque=(a>=.995)&~raw_spill
    fg[opaque]=rgb[opaque]
    spill=(key_pixels(fg,key,hue_degrees=35,saturation=.06,minimum_value=.03)
           |key_pixels(np.rint(fg*255).astype(np.uint8),key,saturation=.08))&(a>0)
    clean=(a>=.95)&~spill
    if spill.any() and not clean.any():
        raise ChromaError('edge_recovery_ambiguous','No reliable interior pixels for edge recovery',frame=frame)
    if not spill.any():return fg,a,{'despilled_pixels':0,'removed_subthreshold_edge_pixels':0}
    from scipy.ndimage import distance_transform_edt
    distance,indices=distance_transform_edt(~clean,return_indices=True)
    ys,xs=np.where(spill);delta=colors-bg;denom=np.maximum((delta*delta).sum(-1),1e-8)
    repaired=fg.copy();removed=0
    for start in range(0,len(xs),4096):
        y,x=ys[start:start+4096],xs[start:start+4096]
        weights=np.clip((rgb[y,x]-bg)@delta.T/denom,0,1)
        error=((bg+weights[...,None]*delta[None]-rgb[y,x,None])**2).sum(-1)
        local=fg[indices[0,y,x],indices[1,y,x]]
        cost=error+.01*((colors[None]-local[:,None])**2).sum(-1)+.002*(weights-a[y,x,None])**2
        choice=cost.argmin(-1);n=np.arange(len(y));scale=rgb.shape[1]/256
        fit=error[n,choice]
        detached=(distance[y,x]>8*scale)|((distance[y,x]>3*scale)&(fit>.01))
        uncertain=detached|(fit>max_edge_fit_error)
        if uncertain.any():
            points=[dict(x=int(px),y=int(py),fit_error=float(e),interior_distance=float(d))
                    for px,py,e,d in zip(x[uncertain],y[uncertain],fit[uncertain],distance[y,x][uncertain])]
            raise ChromaError('edge_recovery_ambiguous','Ambiguous edge requires review; no fallback or erosion applied',frame=frame,
                              details={'uncertain_count':len(points),'pixels':points,'max_edge_fit_error':max_edge_fit_error,
                                       # Pixels far from the character fail at any limit; only fit errors yield to a higher one.
                                       'raisable':not bool(detached[uncertain].any())})
        a[y,x]=weights[n,choice];repaired[y,x]=colors[choice]
        removed+=int((a[y,x]<.5).sum())
    return repaired,a,{'despilled_pixels':len(xs),'removed_subthreshold_edge_pixels':removed,'mode':'raw-composite-fit-to-shared-palette'}


def save_failure(output, error, image=None, alpha=None, foreground=None):
    from .core import write_json
    output=Path(output);folder=output/'quality-failure';folder.mkdir(parents=True,exist_ok=True)
    if image is not None:
        image.convert('RGB').save(folder/'raw.png')
        a=np.ones((image.height,image.width)) if alpha is None else np.asarray(alpha)
        Image.fromarray(np.rint(a.clip(0,1)*65535).astype(np.uint16)).save(folder/'mask.png')
        rgb=np.asarray(image.convert('RGB')) if foreground is None else np.rint(normalized(foreground)*255).clip(0,255).astype(np.uint8)
        rgba=Image.fromarray(np.dstack([rgb,np.rint(a.clip(0,1)*255).astype(np.uint8)]))
        for name,color in [('black','black'),('white','white')]:
            canvas=Image.new('RGBA',rgba.size,color);canvas.alpha_composite(rgba);canvas.convert('RGB').save(folder/(name+'.png'))
    error.evidence=str((output/'quality-failure.json').resolve())
    write_json(output/'quality-failure.json',error.payload())
    return error.payload()


def read_failure(output):
    output=Path(output).resolve();path=output/'quality-failure.json'
    if not path.is_file() or path.is_symlink():return None
    data=json.loads(path.read_text())
    if data.get('error_code') not in ERROR_CODES or data.get('algorithm_version')!=VERSION:
        raise ValueError('Invalid chroma failure report')
    if Path(data.get('evidence','')).resolve()!=path:
        raise ValueError('Chroma evidence path differs from the owned report')
    return data

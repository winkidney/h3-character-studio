import {promptFields, type PromptField, type PromptLayer} from './types';

export const promptLimit=16000;
export const keysFor=(direction:boolean):readonly PromptField[]=>direction?[...promptFields,'direction_detail']:promptFields;
const heading=/^([a-zA-Z][\w-]*):[ \t]*(.*)$/;
const quoted=(line:string)=>line[0]==='\\'&&(line[1]==='\\'||heading.test(line.slice(1)));

export function rawPrompt(layer:PromptLayer,keys:readonly PromptField[]) {
  return keys.map(key=>`${key}:\n${(layer[key]??'').split('\n').map(line=>heading.test(line)||line[0]==='\\'?'\\'+line:line).join('\n')}`).join('\n\n');
}

type Parsed = {layer:PromptLayer}|{error:'heading'|'unknown'|'duplicate'|'limit';line:number};
export function parseRawPrompt(text:string,keys:readonly PromptField[]):Parsed {
  const fields=new Map<PromptField,string[]>();
  let field:PromptField|undefined;
  for(const [index,line] of text.replace(/\r\n?/g,'\n').split('\n').entries()){
    const match=heading.exec(line);
    if(match){
      field=match[1] as PromptField;
      if(!keys.includes(field))return {error:'unknown',line:index+1};
      if(fields.has(field))return {error:'duplicate',line:index+1};
      fields.set(field,match[2]?[match[2]]:[]);
    }else if(field)fields.get(field)!.push(quoted(line)?line.slice(1):line);
    else if(line.trim())return {error:'heading',line:index+1};
  }
  const layer:PromptLayer={};
  let size=0;
  for(const [key,lines] of fields){
    const value=lines.join('\n').trim();
    if(value){layer[key]=value;size+=value.length;}
  }
  return size<=promptLimit?{layer}:{error:'limit',line:0};
}

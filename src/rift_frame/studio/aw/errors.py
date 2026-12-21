"""Lightweight CLI-visible chroma errors; usable without animation extras."""
VERSION = 'chroma-guard-v1'
ERROR_CODES = {'background_palette_conflict', 'foreground_reference_required',
               'background_unverified', 'background_changed', 'foreground_contamination',
               'edge_recovery_ambiguous', 'chroma_erosion_forbidden'}


class ChromaError(ValueError):
    def __init__(self, code, reason, *, frame=None, details=None, stage='processing'):
        super().__init__(reason)
        self.code, self.frame, self.details = code, frame, details or {}
        self.stage, self.evidence = stage, None

    def payload(self):
        return dict(status='blocked' if self.stage == 'input' else 'failed', error=str(self),
                    error_code=self.code, frame=self.frame, details=self.details,
                    evidence=self.evidence, algorithm_version=VERSION)

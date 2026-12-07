from dataclasses import dataclass, field


@dataclass
class Request:
    spec: dict
    kind: dict
    retry: dict
    occ: int = 1
    attempts: list = field(default_factory=list)
    result: str = 'open'
    ended: int | None = None

    @property
    def key(self):
        return self.spec['key']

    @property
    def order(self):
        return self.key, self.occ

    @property
    def deadline(self):
        return self.spec['at'] + self.kind['deadline']


@dataclass
class Attempt:
    request: Request
    number: int
    started: int
    stage: int = 0
    result: str = 'open'
    ended: int | None = None
    waiting_in: str | None = None

    @property
    def identity(self):
        return self.request.key, self.request.occ, self.number

    @property
    def pool(self):
        return self.request.kind['route'][self.stage]

    @property
    def commit_stage(self):
        marker = self.request.kind.get('commit_stage') or 0
        return marker > 0 and marker == self.stage + 1

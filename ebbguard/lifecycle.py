from dataclasses import dataclass, field


@dataclass
class Request:
    spec: dict
    kind: dict
    retry: dict
    attempts: list = field(default_factory=list)
    result: str = 'open'
    ended: int | None = None
    quota_entry: object = None

    @property
    def key(self):
        return self.spec['key']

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
        return self.request.key, self.number

    @property
    def pool(self):
        return self.request.kind['route'][self.stage]

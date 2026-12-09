from app.models.base import CamelModel


class StepResult(CamelModel):
    name: str
    phase: str  # "install" | "command"
    command: list[str]
    workdir: str
    network: bool
    exit_code: int
    timed_out: bool = False
    oom_killed: bool = False
    duration_s: float
    stdout: str = ""
    stderr: str = ""

    def passed(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class SandboxResult(CamelModel):
    project_id: str
    image: str
    ok: bool
    steps: list[StepResult] = []
    file_count: int = 0
    total_bytes: int = 0
    duration_s: float = 0.0
    error: str | None = None
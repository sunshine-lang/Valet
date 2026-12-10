"""保存文件工具实际写入的版本，供交付验收和下载。"""

import hashlib

from agent_api.models import Step
from agent_api.workspace import FileWriteResult

FILE_WRITE_ATTRIBUTE = "valet.file.write"


def record_file_write(step: Step) -> None:
    result = step.output
    if step.status != "ok" or not isinstance(result, FileWriteResult):
        return
    version = {
        "path": result["path"],
        "bytes": result["bytes"],
        "sha256": hashlib.sha256(result.data).hexdigest(),
        "downloadable": result.is_output,
    }
    step.attributes = {**step.attributes, FILE_WRITE_ATTRIBUTE: version}
    if result.is_output:
        step.file_content = result.data

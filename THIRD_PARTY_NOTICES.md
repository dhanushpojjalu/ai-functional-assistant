# Third-party notices

These notices describe upstream terms for dependencies and separately downloaded models. They grant no license to the AFA Studio source.

| Components | Upstream license notices |
| --- | --- |
| React and React DOM, Vite, Tailwind CSS, React Router, Supabase JS, React Markdown, remark-gfm | MIT. Retain each component's copyright and permission notice when distributing its code. |
| Lucide | ISC. Preserve the applicable copyright and permission notices. [Lucide license](https://github.com/lucide-icons/lucide/blob/main/LICENSE) |
| FastAPI, SQLAlchemy, Alembic, Pydantic Settings, python-docx | MIT. Retain the copyright and permission notices. |
| HTTPX, Uvicorn and ReportLab | BSD-family notices. See the license files in their installed distributions for the exact terms. ReportLab's bundled fonts carry separate notices. |
| Psycopg and psycopg-binary | LGPL-3.0-only. Review redistribution and bundled dependency obligations before shipping container images. [Psycopg license](https://github.com/psycopg/psycopg/blob/master/LICENSE.txt) |
| PyMuPDF, used in QA | GNU AGPL 3.0 or Artifex commercial licensing. The runtime image installs only the backend runtime requirements. [PyMuPDF license](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) |
| Ollama | MIT for the runtime. Model licenses apply separately. [Ollama license](https://github.com/ollama/ollama/blob/main/LICENSE) |
| Qwen2.5-Coder 3B | Qwen Research License. Non-commercial research or evaluation only. Distribution of the model or derivatives must follow the upstream redistribution and notice provisions. [Qwen Research License](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct/blob/main/LICENSE) |
| BGE-M3 | MIT. Retain its copyright and permission notices when distributing copies. [Publisher model card](https://huggingface.co/BAAI/bge-m3) |

The source snapshot uses package manifests and a frontend lockfile. Package installation brings in the upstream license files for the selected direct and transitive dependencies. Preserve applicable notices when redistributing compiled assets or container images. Ollama model weights are downloaded separately.

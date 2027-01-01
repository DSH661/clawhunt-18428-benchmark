# Token 估算（tokens）

方法：**char/4 粗估**（已明确标注为估算，未使用外部 tokenizer）。

| 范围 | 字符数 | 估算 token |
|---|---:|---:|
| task docs (TASK/BASELINE/CAPACITY/repro) | 18536 | 4634 |
| initial workspace (code + tests + scripts) | 46306 | 11576 |
| reference solution (code + migrations + docs) | 71067 | 17767 |
| verifier (run_verifier + oracle + variants + reports) | 155087 | 38772 |
| docs/rubric/milestones/trial/audit/records | 73401 | 18350 |
| logs raw outputs | 0 | 0 |
| **合计** | **364397** | **91099** |

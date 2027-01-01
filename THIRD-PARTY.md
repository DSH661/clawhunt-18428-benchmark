# 第三方组件（THIRD-PARTY）

本仓库 **不随包分发任何第三方源代码、二进制、字体、图片或数据**；以下仅列出运行/判分环境依赖（由 `requirements.txt` 或系统提供）：

| 组件 | 版本 | 许可 | 用途 | 是否随包分发 |
|---|---|---|---|---|
| Django | 5.2.20 | BSD-3-Clause | Web 框架（settings/ORM/migrations/middleware/runserver） | 否（pip 安装） |
| psycopg | 3.3.11 | LGPL-3.0（仅作为未修改的库链接使用） | PostgreSQL 驱动（应用与判分器） | 否（pip 安装） |
| PostgreSQL | 16.10 | PostgreSQL License | 数据库（原生实例，需由环境提供，未随包分发） | 否 |
| Python | 3.12 | PSF License | 运行时 | 否 |

- 未使用 DRF、Celery、Redis、Prometheus 客户端库、Docker 镜像或任何前端/素材库；`/metrics` 文本渲染、
  直方图/计数器、JSON formatter 均为本包纯 Python 原创实现。
- `environment/Dockerfile`、`task/initial/Dockerfile`、`docker-compose.yml`、`Makefile`、`solve.sh`、`test.sh`
  仅作参考/交付规范，未在造题机（Windows 原生、无 Docker/make）执行；实测全部使用原生 PostgreSQL + venv。
- 所有素材（数据、SQL、脚本、文档、测试）均由本会话原创生成，无第三方版权内容。

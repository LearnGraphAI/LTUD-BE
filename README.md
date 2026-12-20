# LearnGraph AI — Backend

Backend REST API cho LearnGraph AI, ứng dụng học tập thích ứng thông minh trên Android. Dự án hướng đến việc chuyển đổi học liệu thành bản đồ tri thức, phát hiện lỗ hổng kiến thức và cá nhân hóa quá trình ôn tập bằng AI.

## 1. Giới thiệu

LearnGraph AI hỗ trợ sinh viên hệ thống hóa kiến thức từ slide bài giảng, ảnh chụp và ghi chú. Các chức năng định hướng của hệ thống gồm:

- Xác thực và quản lý hồ sơ người dùng.
- Quản lý môn học và tài liệu học tập.
- Trích xuất nội dung học liệu bằng Multimodal AI.
- Xây dựng Knowledge Graph từ các khái niệm và quan hệ tiên quyết.
- Chẩn đoán lỗ hổng kiến thức và hiển thị mức độ thông thạo.
- Tạo phiên học phục hồi cá nhân hóa, hỗ trợ AI Tutor và ôn tập ngắt quãng.

Xem [API Micro-session](docs/project/MICRO_SESSION.md) để tạo phiên học 10, 15 hoặc 20 phút từ lộ trình cá nhân, lưu tiến độ từng bước và đánh giá lại bằng Diagnostic Quiz. Tính năng dùng bảng `study_sessions` hiện có ở revision `0009_root_cause`.

Xem [API Socratic AI Tutor](docs/project/AI_TUTOR.md) để mở hội thoại theo môn học, hỏi đáp theo tài liệu, xem lại lỗi sai và luyện tập theo 7 chế độ. Backend lưu lịch sử và nguồn tham chiếu từ revision `0010_tutor`. Revision `0011_tutor_practice` lưu đề luyện tập và kết quả đánh giá gần nhất.

Xem [API AI Flashcards](docs/project/AI_FLASHCARDS.md) để tạo bản xem trước từ 7 nguồn, chỉnh sửa và lưu các thẻ đã chọn vào lịch ôn SM-2. Revision `0013_adaptive_cards` hỗ trợ tự sinh 1–5 thẻ cho mỗi khái niệm mới theo số mục tiêu học tập. Dùng GET /api/v1/flashcards?job_id=12 để xem các thẻ của tác vụ có ID 12. Xem [luồng ôn tập và cách chạy worker](docs/project/FLASHCARD_REVIEWS.md).

**Trạng thái:** Health, guest user CRUD và email/password auth đã triển khai. Các tính năng học tập và AI trong danh sách trên là phạm vi phát triển, không phải danh sách API đã hoàn thành. Xem [STATUS.md](STATUS.md) và [API contract](docs/project/API_CONTRACT.md).

## 2. Công nghệ sử dụng

| Thành phần | Công nghệ |
| --- | --- |
| Backend | Python, Flask |
| API documentation & testing | Flasgger, Swagger UI |
| Database | PostgreSQL 17 |
| Cache & session store | Redis 7 (`redis:7-alpine`) |
| Database GUI | pgAdmin 4 |
| ORM & database driver | SQLAlchemy, Psycopg 3 |
| Migration | Flask-Migrate / Alembic |
| Authentication | Flask-JWT-Extended |
| Environment configuration | python-dotenv |
| Testing | Pytest |
| Infrastructure | Docker, Docker Compose |
| Mobile client | Android Native, Java, XML Views |

## 3. Kiến trúc hệ thống

```mermaid
flowchart LR
    A[Android App] <-->|REST API / JSON| B[Flask Backend]
    S[Swagger UI] <-->|HTTP| B
    B <-->|SQLAlchemy / Psycopg| P[(PostgreSQL)]
    B <-->|redis-py| R[(Redis)]
    G[pgAdmin] <-->|SQL| P
    subgraph Docker Compose
        P
        G
        R
    end
```

Flask chạy trực tiếp trên máy phát triển trong môi trường `.venv` hoặc Conda (`ltud-be-dev`). PostgreSQL, pgAdmin và Redis chạy trong Docker. Android giao tiếp với Backend qua HTTP, không kết nối trực tiếp với PostgreSQL hay Redis. SQLite trên Android có thể phục vụ lưu trữ offline-first; đồng bộ dữ liệu với Backend cần được triển khai riêng.

## 4. Cấu trúc thư mục

```text
LTUD-BE/
├── app/
│   ├── controllers/          # Request handling and responses
│   ├── models/               # SQLAlchemy models
│   ├── repositories/         # Database access
│   ├── routes/               # Flask Blueprints and Swagger
│   ├── schemas/              # Validation and serialization
│   ├── services/             # Business logic
│   ├── utils/                # Shared utilities
│   │   ├── logging_config.py # Shared console and request logging
│   │   ├── server_banner.py  # Rich startup banner
│   │   └── startup_logging.py # Startup configuration status
│   ├── __init__.py           # Application factory
│   └── extensions.py         # Flask extensions
├── docker/
│   ├── init/
│   │   └── 001_schema.sql    # Initial PostgreSQL schema
│   └── verify.sql            # Database verification
├── docs/
│   ├── database/             # One Markdown file per table
│   ├── api-rules.md
│   ├── architecture-rules.md
│   ├── database-rules.md
│   ├── project-rules.md
│   ├── security-rules.md
│   └── testing-rules.md
├── tests/
├── .env.example              # Development environment template
├── .gitignore
├── AGENTS.md                 # Coding agent entry point
├── compose.yaml
├── config.py
├── requirements.txt
├── run.py
├── start.bat                 # First-time setup
├── exec.bat                  # Daily startup
└── README.md
```

Luồng xử lý: `Route → Controller → Service → Repository → Model / Database`. Tùy chức năng, các API đơn giản không cần sử dụng tất cả các tầng.

## 5. Yêu cầu môi trường

- Windows (hai script `.bat` được thiết kế cho Windows).
- [Git](https://git-scm.com/).
- [Python](https://www.python.org/downloads/) tương thích với `requirements.txt`, có trong PATH.
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) có Docker Compose V2.
- Kết nối Internet khi cài dependencies và tải Docker images lần đầu.

Mở Docker Desktop và đảm bảo Docker Engine đang hoạt động trước khi chạy script.

```powershell
python --version
docker --version
docker compose version
docker info
```

## 6. Khởi chạy nhanh

### Lần đầu tiên clone dự án

Clone repository từ GitHub (thay `<repository-url>` bằng URL thực tế):

```powershell
git clone <repository-url>
cd LTUD-BE
.\start.bat
```

Hoặc nhấn đúp vào `start.bat` trong File Explorer.

Script thực hiện các bước:

1. Kiểm tra file dự án, Python và Docker.
2. Sao chép `.env.example` thành `.env` nếu chưa có.
3. Tạo `.venv` nếu chưa tồn tại.
4. Nâng cấp pip, cài `requirements.txt` và kiểm tra dependencies.
5. Kiểm tra Docker Compose, pull và build images (nếu có custom build).
6. Gọi `exec.bat` để khởi động PostgreSQL, pgAdmin và Flask.

### Những lần chạy tiếp theo

```powershell
.\exec.bat
```

Nếu vừa kéo code có migration mới, [nâng cấp database đang dùng](#nâng-cấp-database-hiện-có) trước khi chạy `exec.bat`. Script khởi động Docker, kiểm tra database và mở Flask trong một terminal riêng. Không cần cài lại thư viện hoặc activate venv thủ công.

Khi `requirements.txt` hoặc cấu hình Docker thay đổi, chạy lại `start.bat` để chuẩn bị môi trường. Script không ghi đè `.env` hiện có và không xóa Docker volumes.

## 7. Đường dẫn dịch vụ

| Dịch vụ | Địa chỉ mặc định |
| --- | --- |
| Flask Backend (base URL) | http://localhost:5000 |
| Swagger UI | http://localhost:5000/apidocs/ |
| Swagger JSON | http://localhost:5000/apispec_1.json |
| Health API | http://localhost:5000/api/v1/health |
| Redis Health API | http://localhost:5000/api/v1/health/redis |
| pgAdmin | http://localhost:5050/ |
| PostgreSQL (host) | `127.0.0.1:5432` |
| Redis (host) | `127.0.0.1:6379` |
| Android Emulator (API base URL) | `http://10.0.2.2:5000/api/v1/` |

Các địa chỉ trên sử dụng cổng mặc định trong `.env`. Base URL Flask không nhất thiết có route `/`; sử dụng Health API hoặc Swagger để kiểm tra. Với điện thoại thật, sử dụng IP LAN của máy chạy Flask, cùng mạng và cấu hình firewall phù hợp. HTTP và debug chỉ dành cho development.

## 8. Cấu hình môi trường

`.env.example` là nguồn cấu hình mẫu duy nhất cho quy trình setup. File này cần được commit cùng dự án và chứa đầy đủ giá trị development có thể sử dụng ngay.

| Biến | Mục đích |
| --- | --- |
| `HOST`, `PORT`, `FLASK_DEBUG` | Cấu hình Flask server |
| `SECRET_KEY`, `JWT_SECRET_KEY` | Khóa bí mật ứng dụng và JWT |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT` | PostgreSQL |
| `PGADMIN_DEFAULT_EMAIL`, `PGADMIN_DEFAULT_PASSWORD`, `PGADMIN_PORT` | pgAdmin |
| `DATABASE_URL` | SQLAlchemy connection string |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`, `REDIS_PASSWORD`, `REDIS_URL` | Kết nối Redis (`127.0.0.1:6379` khi Flask chạy trên host; dùng service name `redis` nếu Flask chạy trong Docker) |
| `REDIS_KEY_PREFIX`, `REDIS_DEFAULT_TTL_SECONDS`, `REDIS_SESSION_TTL_SECONDS`, `REDIS_SOCKET_TIMEOUT_SECONDS`, `REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS` | Prefix key, TTL mặc định và socket timeout cho Redis |

`DATABASE_URL` sử dụng dạng `postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DB_NAME` khi Flask chạy trên máy host. Cập nhật URL tương ứng khi đổi tài khoản hoặc cổng.

Không commit `.env`, `.venv` hoặc thông tin xác thực thực tế. Các giá trị mẫu development không được tái sử dụng khi triển khai production. Nếu vẫn còn `.env.postgres.example`, chỉ giữ file đó nếu có quy trình khác thực sự sử dụng nó.

## 9. Quản lý database với pgAdmin

1. Mở http://localhost:5050/.
2. Đăng nhập bằng `PGADMIN_DEFAULT_EMAIL` và `PGADMIN_DEFAULT_PASSWORD` trong `.env`.
3. Chọn **Servers → Register → Server**.
4. Tại tab **General**, đặt Name là `LearnGraph PostgreSQL`.
5. Tại tab **Connection**, nhập cấu hình sau rồi chọn Save.

| Field | Value mặc định |
| --- | --- |
| Host name/address | `postgres` |
| Port | `5432` |
| Maintenance database | `learngraph_db` |
| Username | `learngraph` |
| Password | Giá trị `POSTGRES_PASSWORD` trong `.env` |

Dùng hostname `postgres` thay vì `localhost` vì pgAdmin chạy trong Docker. Nếu thay đổi database hoặc username, sử dụng giá trị tương ứng trong `.env`.

Mở **Servers → LearnGraph PostgreSQL → Databases → learngraph_db → Schemas → public → Tables** để xem bảng, columns, constraints, indexes hoặc chọn **View/Edit Data** và **Query Tool**.

### Database schema

| Bảng | Chức năng |
| --- | --- |
| [users](docs/database/users.md) | Hồ sơ người dùng |
| [subjects](docs/database/subjects.md) | Môn học |
| [document_scans](docs/database/document_scans.md) | Tài liệu và nội dung trích xuất |
| [document_concepts](docs/database/document_concepts.md) | Ghi chú và công thức gốc của từng tài liệu |
| [document_edges](docs/database/document_edges.md) | Trọng số liên kết theo từng tài liệu |
| [pending_storage_deletions](docs/database/pending_storage_deletions.md) | Hàng đợi xóa file R2 |
| [flashcards](docs/database/flashcards.md) | Thẻ ôn tập và lịch ôn |
| [concept_nodes](docs/database/concept_nodes.md) | Khái niệm và mức độ thông thạo |
| [concept_edges](docs/database/concept_edges.md) | Quan hệ giữa các khái niệm |
| [quizzes](docs/database/quizzes.md) | Đề luyện tập cố định theo môn |
| [quiz_sessions](docs/database/quiz_sessions.md) | Lượt làm, điểm và thay đổi Mastery |
| [diagnostic_questions](docs/database/diagnostic_questions.md) | Câu hỏi chẩn đoán |
| [quiz_attempts](docs/database/quiz_attempts.md) | Lịch sử trả lời và truy vết lỗi |
| [study_sessions](docs/database/study_sessions.md) | Phiên học phục hồi |

### Chọn cách thiết lập PostgreSQL

Hai cách cùng đưa database đến revision `0015_quiz_feedback`. Xem [Quiz AI và lịch sử từng lượt](docs/project/PRACTICE_QUIZZES.md) để tạo, tiếp tục và làm lại cùng đề. Chạy lệnh từ thư mục `LTUD-BE`. Xem [API kiểm tra kiến thức](docs/project/API_CONTRACT.md#diagnostic-quizzes-access-jwt-subject-owner-only) để tạo đề, nộp câu trả lời và đọc lịch sử. Xem [phân tích lỗi và lộ trình học](docs/project/LEARNING_PATH.md) để kiểm chứng kiến thức tiên quyết sau khi trả lời sai.

| Nhu cầu | Cách thực hiện |
|---|---|
| Tạo mới trên volume trống | Chạy `.\start.bat` khi setup lần đầu hoặc `docker compose up -d --wait postgres` nếu đã có `.env`. Docker tự chạy [schema tổng](docker/init/001_schema.sql). |
| Tạo lại toàn bộ DB local | Dừng Flask và worker, sao lưu nếu cần, chạy `.\reset-db.bat` và xác nhận. **Thao tác này xóa toàn bộ dữ liệu PostgreSQL local**. File trên R2 không được dọn bởi script reset. |
| Giữ dữ liệu trên volume hiện có | [Chạy migration](#nâng-cấp-database-hiện-có). Docker chỉ thực thi file khởi tạo khi volume trống. |

Schema tổng tạo 18 bảng ứng dụng, khóa, ràng buộc, index và ghi phiên bản Alembic trong cùng giao dịch. Sau khi khởi tạo thành công, không cần chạy lại migration cũ hoặc `db stamp`. Xem [danh sách bảng](docs/database/README.md). Thời điểm tuyệt đối dùng `TIMESTAMPTZ` trong PostgreSQL và ISO 8601 UTC với ba chữ số milliseconds, hậu tố `Z` trong API.

### Preview và xác nhận trong 24 giờ

Xem đầy đủ các cột của [document_scans](docs/database/document_scans.md)
và [pending_storage_deletions](docs/database/pending_storage_deletions.md).

1. Gọi `POST /api/v1/subjects/{subject_id}/scans/presign-upload` rồi PUT file lên R2 theo URL và header được trả về.
2. Gọi extract với `subject_id` và `scan_id`. Sau khi xử lý thành công, trạng thái chuyển từ `PROCESSING` sang `PREVIEW` và `expires_at` được đặt sau 24 giờ. Gọi lại cùng ID khi còn `PREVIEW` trả kết quả đã lưu và cấp URL mới, giữ nguyên hạn. Nếu scan đã chuyển sang `FAILED`, cả extract và commit đều trả HTTP 409 `SCAN_FAILED`. Quay lại bước 1 để lấy `scan_id` mới và tải lại file. Bản lỗi không chiếm suất chờ xác nhận.
3. Dùng `GET /api/v1/subjects/{subject_id}/scans/previews` để liệt kê bản nháp và `GET /api/v1/subjects/{subject_id}/scans/{scan_id}/preview` để mở lại. Bản nháp chưa đóng góp vào đồ thị, tìm kiếm, số tài liệu hay tóm tắt môn.
4. Gọi `POST /api/v1/subjects/{subject_id}/graph/commit` với `{"scan_id": 123}`. BE xác nhận dữ liệu đã lưu một lần. Submit lại trả 409. Payload đầy đủ chỉ còn dành cho dữ liệu cũ chưa có hạn hoặc thời điểm xác nhận.
5. Để hủy, gọi `DELETE /api/v1/subjects/{subject_id}/scans/{scan_id}`. Để quét lại, hủy bản cũ rồi tạo lượt upload mới từ bước 1. Mỗi lần quét có `scan_id` riêng.

Mỗi tài khoản có tối đa **5 bản quét chờ xác nhận** trên tất cả môn học. Khi đã đủ 5, `presign-upload` và hai API extract trả HTTP `409 PREVIEW_LIMIT_REACHED` cho lượt mới. Vẫn có thể mở lại, xác nhận hoặc hủy các bản đã có. Lượt đã được cấp URL trước khi đạt giới hạn vẫn phải qua kiểm tra khi extract.

Bản `PENDING` chưa giữ chỗ. Khi bắt đầu extract, `PROCESSING` giữ một chỗ đến khi hoàn tất, thất bại, bị hủy hoặc hết hạn. Khi xác nhận, hủy hoặc hết hạn, chỗ trống có hiệu lực ngay, không cần chờ cleanup. Các bản có sẵn trước khi áp dụng giới hạn vẫn được giữ đến khi người dùng xử lý hoặc hết hạn.

Để xem tất cả bản quét chờ xác nhận của tài khoản đang đăng nhập, gọi `GET /api/v1/scans/previews` với Bearer JWT. API trả `data.total` và `data.previews` trên tất cả môn học, chỉ gồm bản `PREVIEW` còn hạn. Danh sách sắp xếp theo `expires_at` giảm dần, sau đó theo `id` giảm dần. Mỗi bản có `subject_name` để hiển thị, `subject_id` và `id` để mở lại theo đường dẫn ở bước 3. Nếu không có bản nào, API trả `{"total": 0, "previews": []}` trong `data`.

Các lượt cũ ở trạng thái `PROCESSING` chưa có `expires_at` chỉ lưu Markdown và bản tóm tắt nếu có. Có thể gọi lại extract với cùng `scan_id` khi còn hạn để tạo Preview đầy đủ. Với dữ liệu cũ chưa xác nhận, hạn được tính từ `created_at`.

Khi hết hạn, mở lại hoặc xác nhận trả 410. Sau khi dọn, API trả 404. Hạn 24 giờ và thời điểm giải phóng chỗ trống độc lập với lịch dọn dữ liệu.

`python run.py` khởi chạy worker chờ đến **00:00 hằng ngày theo giờ Việt Nam (UTC+7)**. Worker chỉ dọn các bản `PENDING`, `PROCESSING`, `FAILED` và `PREVIEW` đã hết hạn, chưa gắn với dữ liệu đồ thị. Bản `COMPLETED` và bản còn hạn được giữ nguyên. Nếu R2 gặp lỗi, các yêu cầu xóa chưa thành công được giữ trong hàng đợi để thử lại vào đợt dọn tiếp theo.

Với WSGI ngoài, chạy riêng `python -m flask --app run:app scans-cleanup-worker` hoặc đặt lịch lúc 00:00 UTC+7 cho lệnh một lần `python -m flask --app run:app scans-cleanup`. Nếu server tắt lúc 00:00, các bản đã hết hạn vẫn bị chặn và sẽ được dọn vào kỳ tiếp theo. Có thể dùng lệnh một lần để dọn bù.

### Tóm tắt tài liệu và môn học

Các API dưới đây yêu cầu JWT của chủ môn học và dùng tiền tố `/api/v1`.

| API | Hành vi |
|---|---|
| `POST /ai/documents/extract-graph` và `POST /ai/documents/extract-graph-pdf` | Trả thêm `data.document_summary` hoặc `null` kèm cảnh báo khi thiếu bản tóm tắt. |
| `POST /subjects/{subject_id}/graph/commit` | Xác nhận bằng `scan_id`, giữ Markdown và Document Summary, xóa dữ liệu Preview và vô hiệu hóa cache tóm tắt môn. |
| `GET /subjects/{subject_id}/scans/{scan_id}` | Trả thêm bản tóm tắt hiện có, không gọi AI. |
| `GET /subjects/{subject_id}/scans/{scan_id}/summary` | Trả `data.document_summary` và `data.cached`. Tạo bổ sung từ Markdown hoặc ghi chú gốc của tài liệu đã lưu khi thiếu. |
| `GET /subjects/{subject_id}/summary` | Trả `data.subject_summary`, `data.summary_updated_at` và `data.cached`. Tổng hợp theo yêu cầu từ tối đa 500 tài liệu đã hoàn tất. |

Khi thêm, sửa, xóa nguồn hoặc đổi tên môn, lần đọc tiếp theo sẽ tạo lại bản tổng hợp. Nếu nguồn thay đổi trong lúc AI đang xử lý, API trả `409 SUMMARY_SOURCE_CHANGED`. Nếu chưa có tài liệu hoàn tất, API trả `422 NO_COMPLETED_DOCUMENTS`. Lỗi AI không làm mất đồ thị đã lưu.

### Xóa và quét lại tài liệu

Migration `0005_scan_removal` lưu [trọng số liên kết theo tài liệu](docs/database/document_edges.md), tên khái niệm theo nguồn và trạng thái ẩn.

- `DELETE /api/v1/subjects/{subject_id}/scans/{scan_id}` loại bỏ các đóng góp của tài liệu, tính lại độ phủ, yêu cầu bố cục 3D mới và vô hiệu hóa bản tóm tắt môn. Nếu dịch vụ bố cục gặp lỗi, backend giữ tọa độ cũ.
- Khi xóa tài liệu, backend dùng trọng số lớn nhất trong các nguồn còn lại.
- Khi mất nguồn cuối, khái niệm chưa học bị xóa. Khái niệm có tiến độ, lịch sử làm bài, phiên học hoặc flashcard được ẩn và có thể khôi phục khi quét lại cùng khóa trong môn.
- Dữ liệu trước migration không ghi trọng số theo nguồn. Khi không đủ căn cứ để gán cho một tài liệu, backend giữ trọng số cũ cho tới khi một trong hai đầu liên kết mất nguồn.

### Nguồn kiến thức theo lần quét

Migration `0003_document_concepts` sao chép liên kết cùng môn còn lưu trong `concept_nodes.document_id` và nội dung hiện có. Dữ liệu từng bị ghi đè cần được trích xuất lại từ bản gốc. Downgrade sẽ mất các liên kết và ghi chú riêng của từng tài liệu.

Khi xác nhận, backend ghi các khái niệm và liên kết từ Preview. Kết quả đồ thị có `nodes[].document_ids` và chi tiết lần quét có `concepts[]`. Khi nhiều nguồn có ghi chú khác nhau, backend gọi API nội bộ `merge-concept-summaries` và giữ các đoạn riêng biệt nếu dịch vụ gặp lỗi.

### Nâng cấp database hiện có

Dừng Flask và worker đang ghi dữ liệu, kiểm tra `DATABASE_URL` trong `.env` và sao lưu đúng database trước khi nâng cấp. Các lệnh sau dùng PostgreSQL trong Docker Compose của dự án.

```powershell
docker compose up -d --wait postgres
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/learngraph-before-upgrade.dump'
docker compose cp postgres:/tmp/learngraph-before-upgrade.dump ..\learngraph-before-upgrade.dump
.\.venv\Scripts\python.exe -m flask --app run:app db current
```

Kiểm tra bản sao lưu và revision hiện tại. Với database đã có revision, giữ nguyên volume và chạy hai lệnh sau.

```powershell
.\.venv\Scripts\python.exe -m flask --app run:app db upgrade
.\.venv\Scripts\python.exe -m flask --app run:app db current
```

Kết quả mong đợi là `0015_quiz_feedback (head)`. Alembic tự chạy phần còn thiếu từ hai nhánh `0004_flashcards_table` và `0006_scan_previews` trước khi bổ sung các trường cho đề, điểm, phân tích lỗi và hội thoại Tutor. Lần chạy tiếp theo ở cùng revision sẽ không áp dụng lại các migration. Có thể dùng [docker/verify.sql](docker/verify.sql) để kiểm tra bảng, cột, khóa và index.

Nếu `db current` không có kết quả với DB cũ, kiểm tra đúng database, backup và lịch sử schema trước khi tiếp tục. Chỉ với DB cũ chưa dùng Alembic đã xác minh khớp baseline `0001_baseline`, chạy `.\.venv\Scripts\python.exe -m flask --app run:app db stamp 0001_baseline` một lần rồi nâng cấp. Không stamp lại DB có revision. Bản nâng cấp từ hệ thống cũ giữ lại cột `image_path` nếu có. Một số migration chặn downgrade để bảo vệ dữ liệu, nên dùng bản sao lưu đã kiểm tra khi cần phục hồi.

## 10. Chạy thủ công và kiểm thử

Nếu cần debug từng thành phần mà không dùng BAT:

```powershell
# First-time preparation (skip steps already completed)
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .venv\Scripts\python.exe)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

docker compose up -d
docker compose ps
```

Sau khi PostgreSQL sẵn sàng, chạy Flask trong terminal riêng:

```powershell
.\.venv\Scripts\python.exe run.py
```

Kiểm tra API trên Swagger: chọn `GET /api/v1/health`, **Try it out → Execute**, kiểm tra HTTP 200. Kiểm tra database bằng lệnh sau (điều chỉnh user/database nếu đã đổi cấu hình):

```powershell
docker compose exec postgres psql -U learngraph -d learngraph_db -c "\dt"
```

Chạy automated tests và liệt kê routes:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m flask --app run:app routes
```

### Khởi chạy với Conda (`ltud-be-dev`) và kiểm tra Redis trên Docker Desktop

Tạo và kích hoạt môi trường Conda tái lập từ `environment.yml`:

```powershell
conda env create -f environment.yml
conda activate ltud-be-dev
```

Khởi động riêng Redis qua Docker Desktop và kiểm tra kết nối:

```powershell
docker compose up -d redis --wait
docker compose exec -T redis redis-cli ping
```

Chạy tests (kèm kiểm tra Redis thật trên DB test `15`):

```powershell
$env:TEST_REDIS_URL = "redis://127.0.0.1:6379/15"
python -m pytest -v
python -m flask --app run:app routes
```

Health API kiểm tra trạng thái Flask; không mặc định coi HTTP 200 là bằng chứng kết nối database thành công.

## 11. Dừng hệ thống và xử lý lỗi

Dừng Flask bằng `Ctrl+C` trong terminal Flask. Dừng Docker bằng:

```powershell
docker compose stop
```

| Lệnh | Chức năng |
| --- | --- |
| `docker compose ps` | Kiểm tra trạng thái services |
| `docker compose logs postgres` | Xem log database |
| `docker compose logs pgadmin` | Xem log pgAdmin |
| `docker compose down` | Xóa containers và network, giữ named volumes |
| `docker compose up -d` | Khởi động lại services |

| Lỗi thường gặp | Cách xử lý |
| --- | --- |
| Python not found | Cài Python, thêm vào PATH, mở lại terminal |
| Docker Engine is not running | Mở Docker Desktop, chờ Engine sẵn sàng |
| Port already in use | Dừng dịch vụ trùng cổng hoặc cập nhật `.env` và `DATABASE_URL` tương ứng |
| Missing psycopg | Kiểm tra `requirements.txt`, chạy lại `start.bat` |
| Password authentication failed | Kiểm tra `.env`; đổi biến môi trường không tự đổi mật khẩu DB đã khởi tạo |
| Không thấy bảng | Kiểm tra đúng database/schema và log init; refresh Tables trong pgAdmin |
| Flask không mở được | Xem lỗi tại terminal Flask riêng, kiểm tra cổng và cấu hình |

**Cảnh báo:** `docker compose down -v` xóa named volumes của PostgreSQL và pgAdmin. Chỉ dùng khi chủ động reset môi trường development và đã sao lưu dữ liệu cần giữ. Không dùng lệnh này để khởi động thông thường.

## 12. Quy tắc phát triển

- Đọc [AGENTS.md](AGENTS.md) trước khi giao task cho coding agent.
- Tuân thủ các rules tương ứng trong `docs/` và kiến trúc phân tầng hiện tại.
- Mỗi bảng có một file Markdown bằng tiếng Anh trong `docs/database/`, bao gồm columns, constraints, indexes, inbound/outbound references.
- Đồng bộ tài liệu và SQLAlchemy models khi thay đổi schema; dùng migration cho thay đổi sau baseline auth này.
- Không vượt quá 300 dòng cho mỗi tài liệu dành cho agent.
- Cập nhật Swagger khi thêm hoặc thay đổi API; chạy kiểm thử liên quan trước khi commit.
- Không commit secrets, dữ liệu database, virtual environments hoặc cache Python.
## 13. Phạm vi sử dụng

Dự án phục vụ học tập và phát triển LearnGraph AI. Cấu hình Docker và Flask hiện tại hướng đến môi trường local development, chưa phải cấu hình production. Email/password auth đã được triển khai; các module AI, Google Sign-In, đồng bộ offline và API nghiệp vụ khác còn theo tiến độ dự án.
## 14. Email/password auth setup

The implemented Android contract is [API_CONTRACT.md](docs/project/API_CONTRACT.md). Create a dedicated Gmail sender account, enable Google 2-Step Verification, and create an App Password if that account permits it. Some managed/protected accounts do not permit App Passwords. Gmail sending limits apply. Put the **App Password**, never the normal Gmail password, in `SMTP_APP_PASSWORD` in your private `.env`. Never ship SMTP credentials in Android. This is Gmail SMTP transport, not Google Sign-In or OAuth; another transactional mail transport can replace the email service later.

Generate three independent random secrets for `SECRET_KEY`, `JWT_SECRET_KEY` and `OTP_HMAC_KEY`; replace all placeholders in `.env`. For example, run `python -c "import secrets; print(secrets.token_urlsafe(48))"` three separate times and place the results privately. Auth rejects placeholder/weak secrets outside tests. SMTP uses port 587, certificate-verified STARTTLS and a bounded timeout. Health and guest user APIs remain usable if SMTP is not configured; registration returns `EMAIL_SERVICE_UNAVAILABLE` rather than pretending delivery succeeded. Use HTTPS and a production WSGI server outside local development. Run `flask --app run:app auth-cleanup` frequently to remove expired auth records and pending credential hashes.

**Optional owner-executed clean initialization (destructive):** A clean database is only needed when explicitly desired. The commands below permanently remove PostgreSQL data. Back up anything needed first. The confirmed Compose service is `postgres`; the named PostgreSQL data volume is `ltud-be_postgres_data`. `pgadmin` uses separate `ltud-be_pgadmin_data`. Run from this repository root, after stopping/removing this project's containers:

```powershell
docker compose down
docker volume rm ltud-be_postgres_data
docker compose up -d --wait
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB -c "\dt"'
Get-Content docker/verify.sql | docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB'
```

Check `docker compose config --volumes` before volume removal if the Compose project name was overridden. Do not use `docker compose down -v` for a PostgreSQL-only reset: it also removes pgAdmin state. Editing SQL, restarting containers, or rebuilding images does not initialize an existing PostgreSQL volume. `start.bat` and `exec.bat` start containers without resetting volumes. Existing databases require the migration above.

For a manual Gmail smoke test, run `exec.bat` after private SMTP and secret configuration. In `/apidocs/`, submit `POST /api/v1/auth/register` using a test inbox you control, read the six-digit code in that inbox, then submit `/api/v1/auth/register/verify`. Follow with login, `/auth/me`, forgot/verify/reset and logout. Do not copy OTPs, JWTs or passwords into logs, Git or chat. Live Gmail delivery was not part of automated testing.

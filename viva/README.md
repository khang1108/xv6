# OS Viva — Hướng dẫn Cài đặt & Sử dụng

Ứng dụng luyện vấn đáp local-first (1 người dùng, không tài khoản, không cloud) cho 3 đồ án xv6:
- **Lab 01 — User Programs & File System** (6 chủ đề): `pingpong`, `primes`, `cp`, `tree`, `du`, `diff` *(chủ đề `sleep` được lược bỏ theo quyết định thiết kế)*.
- **Lab 02 — System Call** (3 chủ đề): `trace`, `sysinfo`, `ptree` (`pstree`).
- **Lab 03 — Page Table** (3 chủ đề): `ugetpid` (`USYSCALL`), `vmprint`, `pgaccess`.

## Yêu cầu môi trường

- **Python `3.12` + `uv`
- Node.js + `pnpm`
- RISC-V / xv6 toolchain để dùng **Code Lab**: `riscv64-linux-gnu-gcc`, `qemu-system-riscv64`, `gcc`, `perl`, `make`

## Cài đặt lần đầu

```bash
cd viva/backend && uv sync --group dev
cd ../frontend && pnpm install
```

## Khởi chạy ứng dụng

### Chế độ phát triển (Backend + Vite hot-reload)

```bash
cd viva
make dev
```
Mở trình duyệt tại `http://127.0.0.1:5173`.

### Chế độ chạy cục bộ hợp nhất (1 origin `127.0.0.1:8000`)

```bash
cd viva
make start
```
Mở trình duyệt tại `http://127.0.0.1:8000`.

## Cấu hình API & Import dữ liệu 3 Labs

1. Mở màn hình **Settings**:
   - Chọn **OpenAI-Compatible API** (hỗ trợ OpenAI HTTPS, Gemini OpenAI-compat, OpenRouter, hoặc Ollama/vLLM loopback `http://127.0.0.1:11434/v1`), nhập Base URL, Model ID và API key (API key lưu tại `viva/data/.credentials.json` quyền `0600`, không gửi về trình duyệt).
   - Hoặc chọn **Stub Local Provider** để chạy thử toàn bộ tính năng offline không cần API key.
   - Nhấn **Lưu cấu hình** và **Kiểm tra kết nối**.
2. Mở màn hình **Knowledge**:
   - Nhấn **Import cả 3 Lab từ Git Workspace** để trích xuất trực tiếp đề bài trong `docs/` và các cặp commit baseline → code thật của 3 lab trong repository `xv6-labs-2024`, hoặc dùng **Upload ZIP / Patch / Spec** để nạp gói bài nộp bất kỳ.
   - Kiểm tra nhãn nguồn gốc (`verified_baseline`, `patch_supported`, `unknown`) và mở Monaco source/diff viewer hoặc sơ đồ luồng tĩnh Mermaid.
3. Mở **Practice** để luyện thích ứng (có gợi ý 3 mức, follow-up tối đa 2 lượt, giải thích 6 lớp, dẫn chứng source) hoặc **Mock Viva** để làm 9 câu tổng hợp (`3 labs × theory/implementation/scenario`).
4. Mở **Code Lab** để luyện code lại từng bài xv6 trong workspace cô lập (`viva/data/workspaces/<slug>/`):
   - Chọn bài (`pingpong`, `primes`, ..., `pgaccess`): mã giải của bài đó được gỡ bỏ tự động để bạn tự triển khai lại trên nhiều tệp (`Makefile`, `user/*`, `kernel/*`) qua trình khám phá tệp + trình soạn thảo nhiều tab + xem Diff gốc.
   - Nhấn **Build (make)** để kiểm tra lỗi biên dịch (nhảy trực tiếp tới dòng lỗi), nhấn **make qemu** để mở terminal shell xv6 tương tác, và nhấn **Submit** để hệ thống chạy bộ test tự động trên QEMU không giao diện.

## Chạy bộ kiểm thử tự động

```bash
cd viva
make test          # Unit + Integration backend (pytest) và Frontend components (vitest)
make test-e2e      # Build frontend tĩnh + Playwright E2E end-to-end
```

## Giới hạn kỹ thuật đã biết

- Sơ đồ luồng Mermaid là phân tích tĩnh từ AST C (`tree-sitter-c`) và ngữ cảnh mã nguồn; không chạy QEMU hay thu thập runtime trace thật.
- Tệp đề bài PDF dạng ảnh scan chưa hỗ trợ OCR và sẽ hiển thị cảnh báo thiếu văn bản.
- Kết quả đánh giá và mức độ nắm vững trong `Progress` là ước lượng hỗ trợ ôn tập, phụ thuộc chất lượng model được cấu hình khi dùng provider thật.

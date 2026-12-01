"""Canonical 12 Code Lab exercises and per-exercise xv6 workspace stripper."""

from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

from app.errors import AppError
from app.schemas.codelab import DifficultyLevel

_ALLOWED_EXTRACT_PATHS: tuple[str, ...] = (
    "kernel",
    "user",
    "mkfs",
    "Makefile",
    "README",
    ".gdbinit.tmpl-riscv",
)

_SYSINFO_HEADER = """#ifndef _SYSINFO_H_
#define _SYSINFO_H_

struct sysinfo {
  uint64 freemem;
  uint64 nproc;
};

#endif
"""

_PTREE_HEADER = """#ifndef _PTREE_H_
#define _PTREE_H_

struct ptreeinfo {
  int pid;
  int ppid;
  int state;
  uint64 memsize;
  char name[16];
};

#endif
"""

_USYSCALL_HEADER = """#ifndef XV6_USYSCALL_H
#define XV6_USYSCALL_H

struct usyscall {
  int pid;
};

#endif
"""


@dataclass(frozen=True, slots=True)
class ExerciseDef:
    topic_id: str
    lab_id: str
    slug: str
    title: str
    difficulty: DifficultyLevel
    summary: str
    base_commit: str
    remove_user_c: tuple[str, ...]
    remove_uprogs: tuple[str, ...]
    extra_files_from_71ced26: tuple[str, ...]
    seed_headers: dict[str, str]
    description_md: str
    requirements: tuple[str, ...]
    file_hints: tuple[str, ...]
    default_open_files: tuple[str, ...]
    sample_commands: tuple[str, ...]
    starter_template_path: str | None = None
    starter_template_content: str | None = None


EXERCISES: tuple[ExerciseDef, ...] = (
    # ---------------- LAB 01 ----------------
    ExerciseDef(
        topic_id="lab01:pingpong",
        lab_id="lab01",
        slug="pingpong",
        title="pingpong (Pipe & Fork)",
        difficulty="Easy",
        summary="Truyền 1 byte qua lại giữa tiến trình cha và con bằng hai pipe trong xv6.",
        base_commit="4e029f2",
        remove_user_c=("user/pingpong.c",),
        remove_uprogs=("_pingpong",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết chương trình `user/pingpong.c` sử dụng `pipe()`, `fork()`, `read()`, `write()`, `getpid()` và `wait()` để "
            "trao đổi đúng **1 byte** giữa tiến trình cha và tiến trình con qua một cặp đường ống (`parent -> child` và `child -> parent`).\n\n"
            "### Quy trình thực thi\n"
            "1. Tiến trình cha gửi 1 byte qua pipe thứ nhất tới tiến trình con.\n"
            "2. Tiến trình con đọc 1 byte đó, in ra `<child_pid>: received ping\\n`, rồi ghi 1 byte phản hồi qua pipe thứ hai.\n"
            "3. Tiến trình cha đọc 1 byte phản hồi, in ra `<parent_pid>: received pong\\n`, đợi con bằng `wait(0)` rồi thoát `exit(0)`.\n\n"
            "### Lưu ý đa tệp (Makefile)\n"
            "- Code `user/pingpong.c` đã bị xóa khỏi workspace này.\n"
            "- Sau khi tạo `user/pingpong.c`, bạn **bắt buộc phải đăng ký `$U/_pingpong\\`** vào danh sách `UPROGS` trong `Makefile` để `make qemu` biên dịch và đưa lệnh `pingpong` vào `fs.img`."
        ),
        requirements=(
            "Tạo tệp `user/pingpong.c` và thêm `\\t$U/_pingpong\\` vào `UPROGS` trong `Makefile`.",
            "Con in chính xác `<child_pid>: received ping` sau khi nhận byte từ cha.",
            "Cha in chính xác `<parent_pid>: received pong` sau khi nhận byte phản hồi từ con.",
            "Đóng hết đầu đọc/ghi không dùng để tránh deadlock EOF và thu hồi tiến trình con bằng `wait()`.",
        ),
        file_hints=("Makefile", "user/pingpong.c", "user/user.h"),
        default_open_files=("Makefile", "user/user.h"),
        sample_commands=("pingpong", "pingpong; echo OK"),
        starter_template_path="user/pingpong.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  // TODO: tạo 2 pipe, fork(), trao đổi 1 byte ping <-> pong\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    ExerciseDef(
        topic_id="lab01:primes",
        lab_id="lab01",
        slug="primes",
        title="primes (Concurrent Sieve)",
        difficulty="Medium",
        summary="Cài đặt thuật toán sàng nguyên tố Eratosthenes đồng thời (2..280) bằng pipeline các tiến trình.",
        base_commit="4e029f2",
        remove_user_c=("user/primes.c",),
        remove_uprogs=("_primes",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết chương trình `user/primes.c` sử dụng kỹ thuật pipeline (tạo tiến trình con theo tầng bằng `fork` + `pipe`) để tìm các số nguyên tố từ **2 đến 280**.\n\n"
            "### Quy ước đầu ra\n"
            "Mỗi tiến trình lọc đọc số nguyên tố đầu tiên `p` từ pipe bên trái, in `prime <p>\\n`, rồi đẩy các số không chia hết cho `p` sang pipe bên phải.\n\n"
            "### Quản lý tài nguyên xv6\n"
            "- Giới hạn file descriptor mỗi tiến trình là `NOFILE = 16`, bảng tiến trình là `NPROC = 64`: **đóng ngay đầu pipe không dùng** ở cả cha và con và dùng đệ quy tiến trình trước khi chờ `wait(0)` để không bao giờ kẹt EOF hoặc rò rỉ FD."
        ),
        requirements=(
            "Tạo `user/primes.c` và thêm `\\t$U/_primes\\` vào `UPROGS` trong `Makefile`.",
            "In đủ 59 số nguyên tố từ `prime 2` đến `prime 277` theo đúng thứ tự tăng dần.",
            "Đóng mọi đầu pipe thừa trước khi đọc/chờ để pipe truyền EOF sạch sẽ.",
            "Chờ toàn bộ tiến trình con bằng `wait(0)` trước khi kết thúc (chạy liên tiếp 2 lần không lỗi/rò rỉ).",
        ),
        file_hints=("Makefile", "user/primes.c", "kernel/param.h"),
        default_open_files=("Makefile",),
        sample_commands=("primes", "primes; primes; echo OK"),
        starter_template_path="user/primes.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "user/user.h"\n\n'
            "__attribute__((noreturn)) void sieve(int left_read_fd) {\n"
            "  // TODO: đọc p, in \"prime %d\\n\", lọc bội của p qua pipe mới\n"
            "  close(left_read_fd);\n"
            "  exit(0);\n"
            "}\n\n"
            "int main(int argc, char *argv[]) {\n"
            "  // TODO: đẩy các số 2..280 vào pipeline\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    ExerciseDef(
        topic_id="lab01:cp",
        lab_id="lab01",
        slug="cp",
        title="cp (File Copy)",
        difficulty="Easy",
        summary="Sao chép nội dung tệp nguồn sang tệp đích với xử lý ghi đè, nhiều khối và bắt lỗi đầy đủ.",
        base_commit="4e029f2",
        remove_user_c=("user/cp.c",),
        remove_uprogs=("_cp",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết tiện ích dòng lệnh `cp <src> <dst>` trong `user/cp.c` đọc nội dung từ tệp `<src>` và ghi hoàn chỉnh sang `<dst>` theo buffer (ví dụ 512 bytes).\n\n"
            "### Lưu ý quan trọng\n"
            "- Mở đích với `O_WRONLY | O_CREATE | O_TRUNC` để tự động tạo tệp mới hoặc **cắt bỏ phần dư cũ** khi ghi đè tệp ngắn hơn lên tệp dài hơn.\n"
            "- Xử lý vòng lặp short-write (`write()` có thể ghi ít hơn `bytes_read`).\n"
            "- Báo lỗi lên `stderr` (`fd = 2`) và thoát mã khác 0 khi sai số lượng tham số, tệp nguồn không tồn tại, hoặc nguồn/đích là thư mục (`T_DIR`)."
        ),
        requirements=(
            "Tạo `user/cp.c` và thêm `\\t$U/_cp\\` vào `UPROGS` trong `Makefile`.",
            "Sao chép chính xác tệp nhỏ và tệp nhiều khối (như `README`).",
            "Ghi đè tệp đích đã tồn tại bằng cờ `O_TRUNC` (không để sót dữ liệu cũ).",
            "Bắt lỗi sai tham số, không mở được nguồn hoặc nguồn là thư mục.",
        ),
        file_hints=("Makefile", "user/cp.c", "kernel/fcntl.h", "kernel/stat.h"),
        default_open_files=("Makefile", "kernel/fcntl.h"),
        sample_commands=("cp README copy.txt; wc README copy.txt", "echo hi > a; cp a b; cat b"),
        starter_template_path="user/cp.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "kernel/stat.h"\n'
            '#include "kernel/fcntl.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  if (argc != 3) {\n"
            '    fprintf(2, "usage: cp src dst\\n");\n'
            "    exit(1);\n"
            "  }\n"
            "  // TODO: mở src, kiểm tra stat, mở dst (O_WRONLY|O_CREATE|O_TRUNC) và copy\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    ExerciseDef(
        topic_id="lab01:tree",
        lab_id="lab01",
        slug="tree",
        title="tree (Directory Traversal)",
        difficulty="Medium",
        summary="Hiển thị cây thư mục phân cấp kèm tùy chọn giới hạn độ sâu (-L) và chỉ in thư mục (-d).",
        base_commit="4e029f2",
        remove_user_c=("user/tree.c",),
        remove_uprogs=("_tree",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết chương trình `user/tree.c` hỗ trợ cú pháp `tree [path] [-L depth] [-d]`.\n\n"
            "### Quy tắc triển khai\n"
            "- Bỏ qua entry rỗng (`de.inum == 0`) và bỏ qua `.` cùng `..` để tránh đệ quy vô hạn.\n"
            "- Sao chép `de.name` vào buffer `DIRSIZ + 1` và chèn `\\0` (vì tên 14 ký tự trong xv6 không có null-terminator).\n"
            "- Đóng file descriptor của thư mục **trước khi đệ quy** vào thư mục con để không vượt giới hạn `NOFILE = 16`.\n"
            "- `-L <n>`: dừng ở độ sâu `n`; `-d`: chỉ in thư mục."
        ),
        requirements=(
            "Tạo `user/tree.c` và thêm `\\t$U/_tree\\` vào `UPROGS` trong `Makefile`.",
            "In đúng cấu trúc cây thư mục và bỏ qua `.` / `..`.",
            "Hỗ trợ `-L <depth>` giới hạn số tầng duyệt chính xác.",
            "Hỗ trợ `-d` chỉ hiển thị thư mục, đồng thời báo lỗi nếu đường dẫn không tồn tại.",
        ),
        file_hints=("Makefile", "user/tree.c", "kernel/fs.h", "kernel/stat.h"),
        default_open_files=("Makefile", "user/ls.c", "kernel/fs.h"),
        sample_commands=("tree .", "tree . -L 1 -d"),
        starter_template_path="user/tree.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "kernel/stat.h"\n'
            '#include "kernel/fcntl.h"\n'
            '#include "kernel/fs.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  // TODO: parse [path] [-L depth] [-d] và duyệt đệ quy dirent\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    ExerciseDef(
        topic_id="lab01:du",
        lab_id="lab01",
        slug="du",
        title="du (Disk Usage)",
        difficulty="Medium",
        summary="Tính tổng dung lượng (bytes) của tệp và thư mục con trong xv6 kèm cờ -a và -s.",
        base_commit="4e029f2",
        remove_user_c=("user/du.c",),
        remove_uprogs=("_du",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết chương trình `user/du.c` hỗ trợ cú pháp `du [path] [-a] [-s]`.\n\n"
            "### Quy ước tính dung lượng\n"
            "- Cộng `st.size` của các tệp (`T_FILE` / `T_DEVICE`) nằm trong cây; không cộng `st.size` metadata của chính thư mục (thư mục rỗng cho kết quả `0`).\n"
            "- Định dạng mỗi dòng xuất: `<bytes>\\t<path>\\n` (dùng dấu tab `\\t`).\n"
            "- Mặc định: in tổng cho từng thư mục con và thư mục gốc.\n"
            "- `-s` (summary): chỉ in 1 dòng tổng cho đường dẫn gốc.\n"
            "- `-a` (all): in cả dung lượng từng tệp bên trong."
        ),
        requirements=(
            "Tạo `user/du.c` và thêm `\\t$U/_du\\` vào `UPROGS` trong `Makefile`.",
            "In `<bytes>\\t<path>` cho thư mục gốc và từng thư mục con (bỏ qua `.` và `..`).",
            "Cờ `-s` chỉ in 1 dòng tổng của đường dẫn gốc.",
            "Cờ `-a` in thêm các tệp đơn lẻ, đóng FD trước khi đệ quy để không tràn `NOFILE`.",
        ),
        file_hints=("Makefile", "user/du.c", "kernel/fs.h", "kernel/stat.h"),
        default_open_files=("Makefile", "user/ls.c"),
        sample_commands=("du .", "du . -s", "du . -a"),
        starter_template_path="user/du.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "kernel/stat.h"\n'
            '#include "kernel/fcntl.h"\n'
            '#include "kernel/fs.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  // TODO: duyệt stat/dirent, tính tổng st.size và xử lý cờ -a, -s\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    ExerciseDef(
        topic_id="lab01:diff",
        lab_id="lab01",
        slug="diff",
        title="diff (Line Comparison)",
        difficulty="Medium",
        summary="So sánh nội dung hai tệp văn bản theo từng dòng, hỗ trợ báo EOF và chế độ im lặng (-q).",
        base_commit="4e029f2",
        remove_user_c=("user/diff.c",),
        remove_uprogs=("_diff",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết chương trình `user/diff.c` hỗ trợ cú pháp `diff <file1> <file2> [-q]`.\n\n"
            "### Hành vi mong đợi\n"
            "- Nếu 2 tệp giống nhau hoàn toàn: không in gì ra `stdout` và thoát `0`.\n"
            "- Nếu khác nhau ở dòng thứ `k`:\n"
            "  - In `<file1>:<k>: < <line1>` và `<file2>:<k>: > <line2>`.\n"
            "  - Nếu một tệp kết thúc sớm hơn: in `<file>:<k>: < EOF` hoặc `> EOF`.\n"
            "- Nếu truyền cờ `-q`: chỉ in `diff: files differ\\n` rồi dừng ngay khi thấy khác biệt đầu tiên."
        ),
        requirements=(
            "Tạo `user/diff.c` và thêm `\\t$U/_diff\\` vào `UPROGS` trong `Makefile`.",
            "Không in bất kỳ dòng nào khi hai tệp giống nhau hoàn toàn.",
            "Hiển thị dòng khác biệt với ký hiệu `<` / `>` và xử lý độ dài dòng động (tệp lệch số dòng in `EOF`).",
            "Hỗ trợ `-q` in `diff: files differ` và báo lỗi khi thiếu tệp / mở tệp thất bại.",
        ),
        file_hints=("Makefile", "user/diff.c", "user/user.h"),
        default_open_files=("Makefile", "user/user.h"),
        sample_commands=("echo a > f1; echo b > f2; diff f1 f2", "diff f1 f2 -q"),
        starter_template_path="user/diff.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "kernel/stat.h"\n'
            '#include "kernel/fcntl.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  // TODO: đọc từng dòng hai tệp, so sánh và xử lý cờ -q\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    # ---------------- LAB 02 ----------------
    ExerciseDef(
        topic_id="lab02:trace",
        lab_id="lab02",
        slug="trace",
        title="trace (Syscall Tracing)",
        difficulty="Medium",
        summary="Thêm system call trace(int mask) vào kernel và chương trình user trace <mask> <cmd>.",
        base_commit="4e029f2",
        remove_user_c=("user/trace.c",),
        remove_uprogs=("_trace",),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Cài đặt cơ chế theo dõi lời gọi hệ thống (`trace`) xuyên suốt cả user space và kernel space:\n\n"
            "1. **User space**:\n"
            "   - Khai báo `int trace(int);` trong `user/user.h` và `entry(\"trace\");` trong `user/usys.pl`.\n"
            "   - Tạo `user/trace.c` (đăng ký `$U/_trace\\` trong `Makefile`) nhận `<mask> <cmd> [args...]`, gọi `trace(atoi(argv[1]))` rồi `exec(argv[2], &argv[2])`.\n"
            "2. **Kernel space**:\n"
            "   - Thêm `SYS_trace` trong `kernel/syscall.h`.\n"
            "   - Thêm trường `int trace_mask;` vào `struct proc` (`kernel/proc.h`), dọn sạch khi `freeproc` và **kế thừa `np->trace_mask = p->trace_mask`** trong `fork()` (`kernel/proc.c`).\n"
            "   - Cài `sys_trace()` trong `kernel/sysproc.c`, đăng ký vào `syscalls[]` và mảng tên `syscall_names[]` trong `kernel/syscall.c`.\n"
            "   - Trong `syscall(void)` ở `kernel/syscall.c`, nếu `(p->trace_mask >> num) & 1` thì in:\n"
            "     `printf(\"%d: syscall %s -> %ld\\n\", p->pid, name, ret);` (hoặc `%lu`)."
        ),
        requirements=(
            "Thêm `SYS_trace`, `sys_trace`, bảng tên syscall và hook in `<pid>: syscall <name> -> <ret>` trong `kernel/`.",
            "Lưu `trace_mask` trong `struct proc` và kế thừa qua `fork()`.",
            "Tạo stub `user/usys.pl`, khai báo `user/user.h`, tạo `user/trace.c` và thêm `$U/_trace` vào `Makefile`.",
            "Tiến trình không bật trace không bị in log thừa; chạy lại lệnh thông thường sạch hoàn toàn.",
        ),
        file_hints=(
            "kernel/syscall.h",
            "kernel/syscall.c",
            "kernel/sysproc.c",
            "kernel/proc.h",
            "kernel/proc.c",
            "user/usys.pl",
            "user/user.h",
            "user/trace.c",
            "Makefile",
        ),
        default_open_files=(
            "kernel/syscall.h",
            "kernel/syscall.c",
            "kernel/sysproc.c",
            "kernel/proc.h",
            "kernel/proc.c",
            "user/usys.pl",
            "user/user.h",
            "Makefile",
        ),
        sample_commands=("trace 32 grep hello README", "trace 2147483647 grep hello README"),
        starter_template_path="user/trace.c",
        starter_template_content=(
            '#include "kernel/param.h"\n'
            '#include "kernel/types.h"\n'
            '#include "kernel/stat.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  if (argc < 3) {\n"
            '    fprintf(2, "usage: trace mask command\\n");\n'
            "    exit(1);\n"
            "  }\n"
            "  // TODO: gọi trace(atoi(argv[1])) rồi exec()\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    ExerciseDef(
        topic_id="lab02:sysinfo",
        lab_id="lab02",
        slug="sysinfo",
        title="sysinfo (Free Memory & Procs)",
        difficulty="Medium",
        summary="Thêm system call sysinfo(struct sysinfo*) báo cáo tổng byte RAM trống và số tiến trình hoạt động.",
        base_commit="4e029f2",
        remove_user_c=(),
        remove_uprogs=("_sysinfotest",),
        extra_files_from_71ced26=("user/sysinfotest.c",),
        seed_headers={"kernel/sysinfo.h": _SYSINFO_HEADER},
        description_md=(
            "### Mục tiêu\n"
            "Cài đặt system call `int sysinfo(struct sysinfo *);` trả về qua `copyout`:\n"
            "- `freemem`: tổng số byte bộ nhớ vật lý còn trống trong free list của `kernel/kalloc.c` (nhớ giữ `kmem.lock` khi duyệt).\n"
            "- `nproc`: số tiến trình đang tồn tại có `p->state != UNUSED` trong `kernel/proc.c` (giữ `p->lock` từng slot).\n\n"
            "### Các tệp cần chỉnh sửa\n"
            "- `kernel/sysinfo.h` đã được chuẩn bị sẵn trong workspace.\n"
            "- Thêm hàm đếm bộ nhớ trống trong `kernel/kalloc.c` và hàm đếm tiến trình trong `kernel/proc.c`, khai báo nguyên mẫu ở `kernel/defs.h`.\n"
            "- Thêm `SYS_sysinfo` (`kernel/syscall.h`), `sys_sysinfo` (`kernel/sysproc.c` + `kernel/syscall.c`).\n"
            "- Khai báo `struct sysinfo;` + `int sysinfo(struct sysinfo*);` trong `user/user.h` và `entry(\"sysinfo\");` trong `user/usys.pl`.\n"
            "- Bạn có thể xem `user/sysinfotest.c` (và thêm `$U/_sysinfotest\\` vào `Makefile` để tự chạy kiểm tra trên `make qemu`)."
        ),
        requirements=(
            "Khai báo `SYS_sysinfo`, `sys_sysinfo`, `user/usys.pl` và `user/user.h`.",
            "Đếm chính xác tổng byte trong free list (`kalloc.c`, giữ `spinlock`) mỗi trang `PGSIZE` bytes.",
            "Đếm chính xác số tiến trình khác `UNUSED` (`proc.c`, giữ `spinlock`).",
            "Dùng `copyout()` sao chép `struct sysinfo` ra user; trả về `< 0` nếu con trỏ user không hợp lệ.",
        ),
        file_hints=(
            "kernel/sysinfo.h",
            "kernel/kalloc.c",
            "kernel/proc.c",
            "kernel/defs.h",
            "kernel/sysproc.c",
            "kernel/syscall.h",
            "kernel/syscall.c",
            "user/user.h",
            "user/usys.pl",
            "user/sysinfotest.c",
            "Makefile",
        ),
        default_open_files=(
            "kernel/sysinfo.h",
            "kernel/kalloc.c",
            "kernel/proc.c",
            "kernel/sysproc.c",
            "kernel/syscall.h",
            "kernel/syscall.c",
            "user/user.h",
            "user/usys.pl",
        ),
        sample_commands=("sysinfotest",),
    ),
    ExerciseDef(
        topic_id="lab02:ptree",
        lab_id="lab02",
        slug="ptree",
        title="ptree / pstree (Process Tree)",
        difficulty="Medium",
        summary="Thêm syscall ptree(struct ptreeinfo*, int max) thu thập cây tiến trình và lệnh user pstree.",
        base_commit="4e029f2",
        remove_user_c=("user/pstree.c",),
        remove_uprogs=("_pstree",),
        extra_files_from_71ced26=(),
        seed_headers={"kernel/ptree.h": _PTREE_HEADER},
        description_md=(
            "### Mục tiêu\n"
            "1. **System call `int ptree(struct ptreeinfo *buf, int max);`** (`kernel/ptree.h` đã có sẵn):\n"
            "   - Duyệt bảng `proc[NPROC]`, thu thập tối đa `max` tiến trình có `state != UNUSED` (`pid`, `ppid`, `state`, `memsize = p->sz`, `name`).\n"
            "   - Xử lý an toàn `p->parent == 0` -> `ppid = 0` (`init`), nhả `p->lock` trước khi gọi `copyout()`.\n"
            "   - Trả về số phần tử đã ghi nếu thành công, hoặc `-1` nếu `max <= 0` hoặc `copyout` thất bại.\n"
            "2. **Chương trình user `user/pstree.c`** (đăng ký `$U/_pstree\\` trong `Makefile`):\n"
            "   - Gọi `ptree(procs, NPROC)` và in cây phân cấp cha-con (mỗi tầng sâu thụt lề 2 dấu cách):\n"
            "     `<pid> <name> state=<state> mem=<memsize>`"
        ),
        requirements=(
            "Đăng ký `SYS_ptree`, `sys_ptree` trong kernel và `ptree(struct ptreeinfo*, int)` trong `user/user.h`, `user/usys.pl`.",
            "Thu thập đúng `pid`, `ppid`, `state`, `memsize`, `name` (cẩn thận `p->parent == 0` với `init`).",
            "Trả về `-1` khi `max <= 0` hoặc địa chỉ user không hợp lệ (`copyout < 0`); tuân thủ giới hạn `max`.",
            "Viết `user/pstree.c` + thêm `$U/_pstree` vào `Makefile` để in cây tiến trình cha-con trên xv6 shell.",
        ),
        file_hints=(
            "kernel/ptree.h",
            "kernel/proc.c",
            "kernel/defs.h",
            "kernel/sysproc.c",
            "kernel/syscall.h",
            "kernel/syscall.c",
            "user/user.h",
            "user/usys.pl",
            "user/pstree.c",
            "Makefile",
        ),
        default_open_files=(
            "kernel/ptree.h",
            "kernel/proc.c",
            "kernel/sysproc.c",
            "kernel/syscall.h",
            "kernel/syscall.c",
            "user/user.h",
            "user/usys.pl",
            "Makefile",
        ),
        sample_commands=("pstree",),
        starter_template_path="user/pstree.c",
        starter_template_content=(
            '#include "kernel/types.h"\n'
            '#include "kernel/param.h"\n'
            '#include "user/user.h"\n\n'
            "int main(int argc, char *argv[]) {\n"
            "  // TODO: gọi ptree() và in cây tiến trình DFS theo pid/ppid\n"
            "  exit(0);\n"
            "}\n"
        ),
    ),
    # ---------------- LAB 03 ----------------
    ExerciseDef(
        topic_id="lab03:ugetpid",
        lab_id="lab03",
        slug="ugetpid",
        title="ugetpid (USYSCALL Page)",
        difficulty="Hard",
        summary="Ánh xạ trang USYSCALL chỉ đọc chia sẻ PID cho user space để tăng tốc ugetpid() không cần trap.",
        base_commit="71ced26",
        remove_user_c=(),
        remove_uprogs=(),
        extra_files_from_71ced26=(),
        seed_headers={"kernel/usyscall.h": _USYSCALL_HEADER},
        description_md=(
            "### Mục tiêu\n"
            "Tăng tốc `ugetpid()` bằng cách ánh xạ một trang RAM dùng chung giữa kernel và user tại địa chỉ ảo `USYSCALL = TRAPFRAME - PGSIZE` (`kernel/memlayout.h`) chỉ cho phép user đọc.\n\n"
            "### Các phần cần cài đặt\n"
            "1. **`kernel/memlayout.h`**: Định nghĩa `#define USYSCALL (TRAPFRAME - PGSIZE)`.\n"
            "2. **`kernel/proc.h`**: Include `\"usyscall.h\"` và thêm `struct usyscall *usyscall;` vào `struct proc`.\n"
            "3. **`kernel/proc.c`**:\n"
            "   - `allocproc()`: cấp 1 trang bằng `kalloc()`, `memset(..., 0, PGSIZE)` và gán `p->usyscall->pid = p->pid;` (trước khi tạo `proc_pagetable(p)`!).\n"
            "   - `proc_pagetable(p)`: ánh xạ `USYSCALL` với cờ **`PTE_R | PTE_U`** (TUYỆT ĐỐI không bật `PTE_W`); nhớ dọn dẹp `TRAPFRAME` & `TRAMPOLINE` nếu `mappages` lỗi.\n"
            "   - `proc_freepagetable()`: gọi `uvmunmap(pagetable, USYSCALL, 1, 0);`.\n"
            "   - `freeproc()`: gọi `kfree(p->usyscall); p->usyscall = 0;`.\n"
            "4. **User space**: Khai báo `int ugetpid(void);` trong `user/user.h` và cài đặt đọc `((struct usyscall *)USYSCALL)->pid` trong `user/ulib.c`."
        ),
        requirements=(
            "Định nghĩa `USYSCALL = (TRAPFRAME - PGSIZE)` trong `kernel/memlayout.h` và `p->usyscall` trong `kernel/proc.h`.",
            "Cấp phát trong `allocproc()`, giải phóng trong `freeproc()` không rò rỉ bộ nhớ.",
            "Ánh xạ `PTE_R | PTE_U` (chỉ đọc — user ghi vào phải bị kernel trap kill!) và gỡ ánh xạ `uvmunmap` trong `proc_freepagetable`.",
            "Cài đặt `int ugetpid(void)` trong `user/ulib.c` và `user/user.h` hoạt động chính xác qua `fork()` và `exec()`.",
        ),
        file_hints=(
            "kernel/usyscall.h",
            "kernel/memlayout.h",
            "kernel/proc.h",
            "kernel/proc.c",
            "user/ulib.c",
            "user/user.h",
        ),
        default_open_files=(
            "kernel/usyscall.h",
            "kernel/memlayout.h",
            "kernel/proc.h",
            "kernel/proc.c",
            "user/ulib.c",
            "user/user.h",
        ),
        sample_commands=("echo USYSCALL ready; ls",),
    ),
    ExerciseDef(
        topic_id="lab03:vmprint",
        lab_id="lab03",
        slug="vmprint",
        title="vmprint (Page Table Dump)",
        difficulty="Medium",
        summary="Cài đặt hàm vmprint(pagetable_t) duyệt và in cấu trúc cây bảng trang RISC-V Sv39 lúc khởi chạy pid==1.",
        base_commit="71ced26",
        remove_user_c=(),
        remove_uprogs=(),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Viết hàm `void vmprint(pagetable_t)` trong `kernel/vm.c`, khai báo trong `kernel/defs.h`, và gọi nó trong `exec()` (`kernel/exec.c`) **chỉ khi `p->pid == 1`** (trước `return argc;`).\n\n"
            "### Định dạng in chuẩn MIT xv6\n"
            "```\n"
            "page table 0x0000000087f6b000\n"
            "..0: pte 0x0000000021fd9c01 pa 0x0000000087f67000\n"
            ".. ..0: pte 0x0000000021fd9801 pa 0x0000000087f66000\n"
            ".. .. ..0: pte 0x0000000021fd941f pa 0x0000000087f65000\n"
            "...\n"
            "```\n"
            "- Duyệt 512 mục của bảng trang: bỏ qua nếu `(pte & PTE_V) == 0`.\n"
            "- Nếu là nút trung gian `(pte & (PTE_R|PTE_W|PTE_X)) == 0` (chỉ có `PTE_V`) và còn trong giới hạn 3 cấp Sv39, đệ quy xuống `(pagetable_t)PTE2PA(pte)`."
        ),
        requirements=(
            "In dòng đầu `page table %p` với địa chỉ gốc bảng trang.",
            "In các entry hợp lệ với tiền tố `..`, `.. ..`, `.. .. ..` theo độ sâu và định dạng `<indent><idx>: pte %p pa %p`.",
            "Chỉ đệ quy khi entry hợp lệ không phải lá (`(pte & (PTE_R|PTE_W|PTE_X)) == 0`).",
            "Gọi `if(p->pid == 1) vmprint(p->pagetable);` trong `exec()` (`kernel/exec.c`).",
        ),
        file_hints=("kernel/vm.c", "kernel/defs.h", "kernel/exec.c", "kernel/riscv.h"),
        default_open_files=("kernel/vm.c", "kernel/defs.h", "kernel/exec.c"),
        sample_commands=("echo Kiểm tra log boot phía trên init: starting sh",),
    ),
    ExerciseDef(
        topic_id="lab03:pgaccess",
        lab_id="lab03",
        slug="pgaccess",
        title="pgaccess (Accessed Bit Detection)",
        difficulty="Hard",
        summary="Cài đặt syscall pgaccess(base, len, mask) kiểm tra bit PTE_A, xóa bit sau khi đọc và đồng bộ TLB.",
        base_commit="71ced26",
        remove_user_c=(),
        remove_uprogs=(),
        extra_files_from_71ced26=(),
        seed_headers={},
        description_md=(
            "### Mục tiêu\n"
            "Cài đặt system call `int pgaccess(void *base, int len, void *mask);` phát hiện những trang nhớ nào của tiến trình vừa được truy cập (đọc/ghi) dựa trên bit phần cứng RISC-V `PTE_A` (`1L << 6`).\n\n"
            "### Logic bắt buộc trong `sys_pgaccess()`\n"
            "1. Đọc đối số `(base, len, mask_addr)`. Kiểm tra biên `len >= 0 && len <= 32` và không tràn `MAXVA`, trả về `-1` nếu không hợp lệ.\n"
            "2. Với từng trang `i = 0 .. len - 1` tại `va = (uint64)base + (uint64)i * PGSIZE`:\n"
            "   - Dùng `walk(p->pagetable, va, 0)` (không cấp phát thêm bảng trang nếu chưa ánh xạ!).\n"
            "   - Nếu `pte != 0 && (*pte & PTE_V) && (*pte & PTE_A)`: bật bit `i` trong `curMask`, tắt bit `*pte &= ~PTE_A`, và **làm tươi TLB (`sfence_vma()`)** để CPU ghi lại `PTE_A` ở lần truy cập kế tiếp.\n"
            "3. Dùng `copyout()` chép `uint` (4 byte) `curMask` ra địa chỉ user `mask_addr`; trả về `-1` nếu `copyout` lỗi."
        ),
        requirements=(
            "Định nghĩa `#define PTE_A (1L << 6)` trong `kernel/riscv.h`.",
            "Thêm `SYS_pgaccess`, `sys_pgaccess`, đăng ký `user/usys.pl` và khai báo `int pgaccess(void *base, int len, void *mask);` trong `user/user.h`.",
            "Kiểm tra `PTE_V && PTE_A` qua `walk(pagetable, va, 0)`, xóa `~PTE_A` và làm tươi TLB (`sfence_vma`).",
            "Kiểm tra biên `len < 0 || len > 32`, địa chỉ tràn `MAXVA`, và con trỏ `mask` không hợp lệ -> trả về `-1`.",
        ),
        file_hints=(
            "kernel/riscv.h",
            "kernel/syscall.h",
            "kernel/syscall.c",
            "kernel/sysproc.c",
            "kernel/vm.c",
            "user/usys.pl",
            "user/user.h",
        ),
        default_open_files=(
            "kernel/riscv.h",
            "kernel/syscall.h",
            "kernel/syscall.c",
            "kernel/sysproc.c",
            "user/usys.pl",
            "user/user.h",
        ),
        sample_commands=("echo Ready to test pgaccess via Submit",),
    ),
)

EXERCISES_BY_SLUG: dict[str, ExerciseDef] = {ex.slug: ex for ex in EXERCISES}


def get_exercise_or_404(slug: str) -> ExerciseDef:
    ex = EXERCISES_BY_SLUG.get(slug)
    if ex is None:
        raise AppError("EXERCISE_NOT_FOUND", f"Không tìm thấy bài tập '{slug}'.", http_status=404)
    return ex


def _git_commit_exists(repo_root: Path, commit: str) -> bool:
    if not (repo_root / ".git").exists():
        return False
    res = subprocess.run(
        ["git", "-C", str(repo_root), "cat-file", "-e", f"{commit}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    return res.returncode == 0


def _extract_tree_from_repo(repo_root: Path, commit: str, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    if _git_commit_exists(repo_root, commit):
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "archive", "--format=tar", commit, *_ALLOWED_EXTRACT_PATHS],
            capture_output=True,
        )
        if proc.returncode != 0:
            raise AppError(
                "WORKSPACE_INIT_FAILED",
                f"Không thể giải nén mã nguồn từ commit {commit}: {proc.stderr.decode('utf-8', errors='replace')}",
                http_status=500,
            )
        with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:*") as tf:
            for member in tf.getmembers():
                # Strip leading slashes / guard against traversal inside git archive output
                clean_name = member.name.lstrip("/")
                if ".." in Path(clean_name).parts or member.issym() or member.islnk():
                    continue
                tf.extract(member, path=target_dir, filter="data")
        return

    # Fallback for test fixtures without full commit history: copy allowed paths cleanly
    for item in _ALLOWED_EXTRACT_PATHS:
        src = repo_root / item
        dst = target_dir / item
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dst, symlinks=False, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)


def _strip_uprog_from_makefile(makefile_path: Path, prog_name: str) -> None:
    if not makefile_path.is_file():
        return
    raw = makefile_path.read_text(encoding="utf-8", errors="replace")
    pattern = re.compile(rf"^[ \t]*\$U/{re.escape(prog_name)}\\?\r?\n?", re.MULTILINE)
    updated = pattern.sub("", raw)
    if updated != raw:
        makefile_path.write_text(updated, encoding="utf-8")


def _extract_single_file_from_git(repo_root: Path, commit: str, rel_path: str) -> str | None:
    if not _git_commit_exists(repo_root, commit):
        candidate = repo_root / rel_path
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")
        return None
    res = subprocess.run(
        ["git", "-C", str(repo_root), "show", f"{commit}:{rel_path}"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return None
    return res.stdout


def initialize_stripped_workspace(repo_root: Path, workspace_root: Path, ex: ExerciseDef) -> None:
    """Create immutable .base/ and mutable current/ directories with the target exercise stripped."""
    base_dir = workspace_root / ".base"
    current_dir = workspace_root / "current"

    if base_dir.exists():
        shutil.rmtree(base_dir, ignore_errors=True)
    if current_dir.exists():
        shutil.rmtree(current_dir, ignore_errors=True)

    _extract_tree_from_repo(repo_root, ex.base_commit, base_dir)

    # Remove target user source files and Makefile UPROGS registrations
    for rel_file in ex.remove_user_c:
        p = base_dir / rel_file
        if p.exists():
            p.unlink()

    makefile_path = base_dir / "Makefile"
    for prog in ex.remove_uprogs:
        _strip_uprog_from_makefile(makefile_path, prog)

    # Copy any reference user files specified by the lab (e.g. sysinfotest.c for inspection)
    for rel_file in ex.extra_files_from_71ced26:
        content = _extract_single_file_from_git(repo_root, "71ced26", rel_file)
        if content is not None:
            dst = base_dir / rel_file
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content, encoding="utf-8")

    # Seed standardized ABI struct headers (sysinfo.h, ptree.h, usyscall.h)
    for rel_file, header_text in ex.seed_headers.items():
        dst = base_dir / rel_file
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(header_text, encoding="utf-8")

    # Clone clean baseline into mutable current/
    shutil.copytree(base_dir, current_dir, symlinks=False)

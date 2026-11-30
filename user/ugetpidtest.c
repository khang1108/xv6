#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/memlayout.h"
#include "kernel/usyscall.h"
#include "user/user.h"

static void
fail(const char *tc, const char *reason)
{
  printf("[FAIL] %s: %s (pid=%d)\n", tc, reason, getpid());
  exit(1);
}

static void
itoa_simple(int val, char *buf)
{
  char tmp[16];
  int n = 0;
  if(val == 0){
    buf[0] = '0';
    buf[1] = '\0';
    return;
  }
  while(val > 0){
    tmp[n++] = '0' + (val % 10);
    val /= 10;
  }
  for(int i = 0; i < n; i++)
    buf[i] = tmp[n - 1 - i];
  buf[n] = '\0';
}

// TC1: Kiểm tra khớp PID trực tiếp trên tiến trình đơn.
static void
tc1_single_process(void)
{
  int kpid = getpid();
  int upid = ugetpid();
  if(kpid != upid)
    fail("TC1", "ugetpid() != getpid()");
  printf("[PASS] TC1 single process: getpid=%d, ugetpid=%d\n", kpid, upid);
}

// TC2: Cây tiến trình cha - 8 con - 8 cháu sống đồng thời (kiểm tra cô lập USYSCALL).
static void
tc2_concurrent_tree(void)
{
  enum { NCHILD = 8 };
  int barrier[2];
  int pids[NCHILD];

  if(pipe(barrier) < 0)
    fail("TC2", "pipe failed");

  int parent_pid = getpid();
  for(int i = 0; i < NCHILD; i++){
    int pid = fork();
    if(pid < 0)
      fail("TC2", "fork child failed");
    if(pid == 0){
      close(barrier[1]);
      // Tạo thêm một tiến trình cháu ở mỗi nhánh.
      int gpid = fork();
      if(gpid < 0)
        exit(2);
      if(gpid == 0){
        char ch;
        read(barrier[0], &ch, 1);
        close(barrier[0]);
        if(ugetpid() != getpid() || ugetpid() == parent_pid)
          exit(3);
        exit(0);
      }
      char ch;
      read(barrier[0], &ch, 1);
      close(barrier[0]);

      int gst = -1;
      wait(&gst);
      if(gst != 0)
        exit(4);
      if(ugetpid() != getpid() || ugetpid() == parent_pid || ugetpid() == gpid)
        exit(5);
      exit(0);
    }
    pids[i] = pid;
  }

  close(barrier[0]);
  // Giải phóng đồng loạt tất cả 16 tiến trình con & cháu đang sống cùng lúc.
  for(int i = 0; i < 2 * NCHILD; i++)
    write(barrier[1], "x", 1);
  close(barrier[1]);

  for(int i = 0; i < NCHILD; i++){
    for(int j = i + 1; j < NCHILD; j++){
      if(pids[i] == pids[j])
        fail("TC2", "duplicate child PIDs");
    }
  }

  for(int i = 0; i < NCHILD; i++){
    int st = -1;
    if(wait(&st) < 0 || st != 0)
      fail("TC2", "child/grandchild PID mismatch");
  }

  if(ugetpid() != parent_pid)
    fail("TC2", "parent USYSCALL corrupted");
  printf("[PASS] TC2 concurrent fork tree: %d children + %d grandchildren isolated\n",
         NCHILD, NCHILD);
}

// TC3: Bảo toàn ánh xạ USYSCALL sau khi thay bảng trang mới bằng exec().
static void
tc3_across_exec(void)
{
  int pid = fork();
  if(pid < 0)
    fail("TC3", "fork failed");
  if(pid == 0){
    int before = ugetpid();
    if(before != getpid())
      exit(2);
    char expected_str[16];
    itoa_simple(before, expected_str);
    char *argv[] = { "ugetpidtest", "--exec-verify", expected_str, 0 };
    exec("ugetpidtest", argv);
    exit(3);
  }

  int st = -1;
  if(wait(&st) < 0 || st != 0)
    fail("TC3", "ugetpid mismatch after exec()");
  printf("[PASS] TC3 preserve across exec(): new pagetable keeps PID=%d\n", pid);
}

// TC4: Ràng buộc chỉ đọc (PTE_R | PTE_U, không PTE_W) trên trang USYSCALL.
static void
tc4_readonly_protection(void)
{
  int orig_pid = ugetpid();
  int pid = fork();
  if(pid < 0)
    fail("TC4", "fork failed");
  if(pid == 0){
    volatile struct usyscall *u = (volatile struct usyscall *)USYSCALL;
    u->pid = 99999; // Phải gây Store Page Fault và bị kernel kill (-1).
    exit(0);
  }

  int st = 0;
  if(wait(&st) < 0)
    fail("TC4", "wait failed");
  if(st != -1)
    fail("TC4", "write to read-only USYSCALL was not trapped");
  if(ugetpid() != orig_pid)
    fail("TC4", "parent USYSCALL modified");
  printf("[PASS] TC4 read-only guard: write to USYSCALL trapped (exit=%d)\n", st);
}

// TC5: Stress test 100 chu kỳ fork/exit (vượt NPROC=64) & kiểm tra rò rỉ RAM.
static void
tc5_stress_and_memleak(void)
{
  enum { ROUNDS = 100 };
  struct sysinfo before, after;

  if(sysinfo(&before) < 0)
    fail("TC5", "sysinfo(before) failed");

  for(int i = 0; i < ROUNDS; i++){
    int pid = fork();
    if(pid < 0)
      fail("TC5", "fork failed under stress");
    if(pid == 0){
      if(ugetpid() != getpid())
        exit(1);
      exit(0);
    }
    int st = -1;
    if(wait(&st) < 0 || st != 0)
      fail("TC5", "child failed during stress loop");
  }

  if(sysinfo(&after) < 0)
    fail("TC5", "sysinfo(after) failed");
  if(before.freemem != after.freemem)
    fail("TC5", "physical memory leaked across fork/exit");

  printf("[PASS] TC5 stress %d forks: 0 leaks (freemem=%lu bytes)\n",
         ROUNDS, after.freemem);
}

// TC6: Đo thông lượng thực tế giữa getpid() (ecall trap) và ugetpid() (USYSCALL).
static void
tc6_speedup_benchmark(void)
{
  enum { WINDOW_TICKS = 10, BATCH = 10000 };
  volatile int acc = 0;
  int t0, t, dt_sys;

  t0 = uptime();
  while((t = uptime()) == t0)
    ;
  uint64 sys_ops = 0;
  while((dt_sys = uptime() - t) < WINDOW_TICKS){
    for(int i = 0; i < BATCH; i++)
      acc += getpid();
    sys_ops += BATCH;
  }

  t0 = uptime();
  while((t = uptime()) == t0)
    ;
  uint64 usr_ops = 0;
  while(uptime() - t < dt_sys){
    for(int i = 0; i < BATCH; i++)
      acc += ugetpid();
    usr_ops += BATCH;
  }

  if(sys_ops == 0 || usr_ops <= sys_ops)
    fail("TC6", "ugetpid() did not outperform getpid()");

  uint64 ratio_x10 = (usr_ops * 10) / sys_ops;
  printf("[PASS] TC6 benchmark (%d ticks): getpid=%lu vs ugetpid=%lu (%lu.%lux)\n",
         dt_sys, sys_ops, usr_ops, ratio_x10 / 10, ratio_x10 % 10);
  (void)acc;
}

int
main(int argc, char *argv[])
{
  // Nhánh phụ phục vụ kiểm thử bảo toàn qua exec() ở TC3.
  if(argc == 3 && strcmp(argv[1], "--exec-verify") == 0){
    int expected = atoi(argv[2]);
    if(getpid() != expected || ugetpid() != expected)
      exit(1);
    exit(0);
  }

  printf("=== ugetpidtest: running 6 test cases ===\n");
  tc1_single_process();
  tc2_concurrent_tree();
  tc3_across_exec();
  tc4_readonly_protection();
  tc5_stress_and_memleak();
  tc6_speedup_benchmark();
  printf("=== ugetpidtest: ALL 6 TEST CASES PASSED ===\n");
  exit(0);
}

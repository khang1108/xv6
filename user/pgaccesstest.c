#include "kernel/param.h"
#include "kernel/fcntl.h"
#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/memlayout.h"
#include "user/user.h"

static volatile char sink;

static void
fail(const char *tc, const char *reason)
{
  printf("[FAIL] %s: %s\n", tc, reason);
  exit(1);
}

// Bộ sinh giả ngẫu nhiên tất định (xorshift32) cho stress test.
static uint
rng_next(uint *state)
{
  uint x = *state;
  x ^= x << 13;
  x ^= x >> 17;
  x ^= x << 5;
  *state = x;
  return x;
}

// TC1: Trạng thái rỗng (không chạm trang nào sau khi xóa cờ khởi tạo -> mask = 0).
static void
tc1_empty_access(char *buf)
{
  uint abits = 0xffffffffU;
  if(pgaccess(buf, 32, &abits) < 0)
    fail("TC1", "initial clear failed");

  abits = 0xdeadbeefU;
  if(pgaccess(buf, 32, &abits) < 0)
    fail("TC1", "second call failed");
  if(abits != 0)
    fail("TC1", "expected mask 0x0 when no pages touched");

  printf("[PASS] TC1 empty window: mask=0x%x\n", abits);
}

// TC2: Phân biệt đọc thuần túy (PTE_A) và ghi (PTE_A | PTE_D).
static void
tc2_read_vs_write(char *buf)
{
  uint abits = 0;
  // Chỉ đọc trang 2 và 11 (không ghi, không bật PTE_D).
  sink = buf[2 * PGSIZE + 7];
  sink = buf[11 * PGSIZE + 2048];
  // Ghi vào trang 5 và 19.
  buf[5 * PGSIZE] = 42;
  buf[19 * PGSIZE + 4095] = 99;

  uint expected = (1U << 2) | (1U << 5) | (1U << 11) | (1U << 19);
  if(pgaccess(buf, 32, &abits) < 0)
    fail("TC2", "pgaccess failed");
  if(abits != expected)
    fail("TC2", "read/write bitmask mismatch");

  printf("[PASS] TC2 read-only {2,11} + write {5,19}: mask=0x%x\n", abits);
}

// TC3: Đa truy vấn liên tiếp có tập trang giao nhau (kiểm tra xóa PTE_A + sfence.vma).
static void
tc3_multiquery_reaccess(char *buf)
{
  uint abits = 0;

  // Truy vấn 1: chạm tập S1 = {1, 4, 10}.
  buf[1 * PGSIZE] += 1;
  sink = buf[4 * PGSIZE];
  buf[10 * PGSIZE] += 1;
  uint s1 = (1U << 1) | (1U << 4) | (1U << 10);
  if(pgaccess(buf, 32, &abits) < 0 || abits != s1)
    fail("TC3", "query S1 mismatch");

  // Truy vấn 2: chạm tập S2 = {4, 15, 30} (trang 4 được chạm lại ngay sau khi xóa cờ!).
  sink = buf[4 * PGSIZE + 16];
  buf[15 * PGSIZE] += 1;
  sink = buf[30 * PGSIZE + 32];
  uint s2 = (1U << 4) | (1U << 15) | (1U << 30);
  if(pgaccess(buf, 32, &abits) < 0 || abits != s2)
    fail("TC3", "query S2 mismatch (re-accessed page 4 or stale S1 bits)");

  // Truy vấn 3: không chạm thêm -> phải về 0.
  if(pgaccess(buf, 32, &abits) < 0 || abits != 0)
    fail("TC3", "query S3 expected 0");

  printf("[PASS] TC3 multi-query S1->S2->empty (TLB re-access verified)\n");
}

// TC4: Các trường hợp biên (len=0, len=1, bit 0&31, full 32 trang, lệch trang, vùng chưa map).
static void
tc4_boundary_and_unmapped(char *buf)
{
  uint abits = 0x12345678U;

  // 4a. len = 0 -> trả về 0, mask = 0.
  buf[0] += 1;
  if(pgaccess(buf, 0, &abits) < 0 || abits != 0)
    fail("TC4", "len=0 failed");
  // Dọn lại bit trang 0 vừa chạm với len = 1.
  if(pgaccess(buf, 1, &abits) < 0 || abits != 1U)
    fail("TC4", "len=1 failed");

  // 4b. Hai đầu mút bit 0 và bit 31 (0x80000001).
  sink = buf[0];
  buf[31 * PGSIZE + 4095] ^= 1;
  if(pgaccess(buf, 32, &abits) < 0 || abits != ((1U << 0) | (1U << 31)))
    fail("TC4", "boundary bits 0 & 31 failed");

  // 4c. Toàn bộ 32/32 trang (full mask 0xFFFFFFFF).
  for(int i = 0; i < 32; i++)
    sink = buf[i * PGSIZE + i];
  if(pgaccess(buf, 32, &abits) < 0 || abits != 0xffffffffU)
    fail("TC4", "full 32-page mask 0xffffffff failed");

  // 4d. Địa chỉ base không căn chỉnh đầu trang (buf + 371).
  buf[3 * PGSIZE + 500] += 1;
  if(pgaccess(buf + 371, 8, &abits) < 0 || abits != (1U << 3))
    fail("TC4", "unaligned base address failed");

  // 4e. Vùng nhớ một nửa đã map, một nửa đã thu hồi bằng sbrk(-4*PGSIZE).
  char * tail = sbrk(8 * PGSIZE);
  if(tail == (char *)-1)
    fail("TC4", "sbrk grow failed");
  if(pgaccess(tail, 8, &abits) < 0)
    fail("TC4", "sbrk clear failed");
  tail[0 * PGSIZE] = 1;
  tail[3 * PGSIZE] = 1;
  if(sbrk(-4 * PGSIZE) == (char *)-1)
    fail("TC4", "sbrk shrink failed");

  struct sysinfo si_before, si_after;
  sysinfo(&si_before);
  if(pgaccess(tail, 8, &abits) < 0)
    fail("TC4", "pgaccess across unmapped pages failed");
  sysinfo(&si_after);
  if(abits != ((1U << 0) | (1U << 3)))
    fail("TC4", "unmapped pages produced wrong bits");
  if(si_before.freemem != si_after.freemem)
    fail("TC4", "walk() unexpectedly allocated page tables");
  sbrk(-4 * PGSIZE);

  printf("[PASS] TC4 boundaries: len={0,1,32}, full=0xffffffff, unaligned & unmapped\n");
}

// TC5: Đầu vào không hợp lệ & bảo vệ vùng nhớ kernel/chỉ đọc.
static void
tc5_invalid_inputs(char *buf)
{
  uint abits = 0;
  int rejected = 0;

  if(pgaccess(buf, -1, &abits) < 0) rejected++;
  if(pgaccess(buf, 33, &abits) < 0) rejected++;
  if(pgaccess((void *)MAXVA, 1, &abits) < 0) rejected++;
  // Bẫy tràn số học 64-bit: base + i * PGSIZE quay vòng về 0.
  if(pgaccess((void *)0xfffffffffffff000UL, 4, &abits) < 0) rejected++;
  // Con trỏ mask ngoài không gian hợp lệ.
  if(pgaccess(buf, 4, (void *)0xffffffffffffffffUL) < 0) rejected++;
  // Con trỏ mask trỏ vào trang chỉ đọc USYSCALL hoặc vùng mã lệnh text.
  if(pgaccess(buf, 4, (void *)USYSCALL) < 0) rejected++;
  if(pgaccess(buf, 4, (void *)tc5_invalid_inputs) < 0) rejected++;

  if(rejected != 7)
    fail("TC5", "kernel accepted an invalid or read-only argument");

  printf("[PASS] TC5 invalid/adversarial inputs: %d/7 cases safely rejected (-1)\n",
         rejected);
}

// TC6: Kiểm thử ngẫu nhiên (50 truy vấn sinh ngẫu nhiên đối chiếu đáp án mẫu).
static void
tc6_random_stress(char *buf)
{
  enum { QUERIES = 50 };
  uint seed = 20261129U;
  uint abits = 0;

  if(pgaccess(buf, 32, &abits) < 0)
    fail("TC6", "initial clear failed");

  for(int q = 0; q < QUERIES; q++){
    int len = (int)(rng_next(&seed) % 32U) + 1;
    uint mask_limit = (len == 32) ? 0xffffffffU : ((1U << len) - 1U);
    uint expected = rng_next(&seed) & mask_limit;

    for(int i = 0; i < len; i++){
      if((expected >> i) & 1U){
        uint offset = rng_next(&seed) % PGSIZE;
        if(rng_next(&seed) & 1U)
          sink = buf[i * PGSIZE + offset];
        else
          buf[i * PGSIZE + offset] ^= 0x5a;
      }
    }

    if(pgaccess(buf, len, &abits) < 0)
      fail("TC6", "pgaccess failed during stress");
    if(abits != expected)
      fail("TC6", "randomized oracle mismatch");
  }

  // Đảm bảo trang ngoài phạm vi len của vòng cuối cùng cũng được dọn sạch.
  pgaccess(buf, 32, &abits);
  printf("[PASS] TC6 randomized oracle stress: %d/50 random queries matched\n",
         QUERIES);
}

int
main(void)
{
  // Cấp vùng nhớ căn chỉnh chẵn trang (page-aligned) 32 trang bằng sbrk().
  char *raw = sbrk(33 * PGSIZE);
  if(raw == (char *)-1)
    fail("INIT", "sbrk failed");
  char *buf = (char *)PGROUNDUP((uint64)raw);

  printf("=== pgaccesstest: running 6 test cases ===\n");
  tc1_empty_access(buf);
  tc2_read_vs_write(buf);
  tc3_multiquery_reaccess(buf);
  tc4_boundary_and_unmapped(buf);
  tc5_invalid_inputs(buf);
  tc6_random_stress(buf);
  printf("=== pgaccesstest: ALL 6 TEST CASES PASSED ===\n");

  sbrk(-33 * PGSIZE);
  exit(0);
}

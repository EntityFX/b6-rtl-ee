/*
 * besm6_ps_media.c -- skeleton ARM (PS) media/swap service for the Zynq-7020
 * BESM-6 profile.
 *
 * This is deliberately a bring-up skeleton, not a production daemon.  It shows
 * the PS/PL contract implemented by fpga/zynq/rtl/besm6_zynq_axil_ctrl.sv and
 * the SD/FAT layout from docs/paging-swap.md:
 *
 *   * PL media word store: 64-bit AXI-Lite beat per 48-bit word, byte address
 *     = reserved_ddr_base + (word_addr << 3).
 *   * SD/FAT image format: 6 bytes/word, 1024-word page = 6144 B = 12 SD
 *     sectors, 256-word sector = 1536 B = 3 SD sectors.
 *   * The PL media controller reads/writes the DDR window directly.  The ARM
 *     loads pages from SD into that window and writes dirty pages back.
 *   * Paging is opt-in.  The ARM programs PTE/RP/RZ CSRs and services
 *     page-fault swaps.  Dirty write-back is gated by the PTE modified bit.
 *
 * NOT tested on hardware here: there is no Zynq board, Petalinux image or
 * Vivado bitstream in this repository.  Treat the addresses, cache handling
 * and FAT layer as placeholders for the real board BSP.
 *
 * Build (ARM Linux, glibc):
 *   gcc -O2 -Wall -Wextra -o besm6_ps_media besm6_ps_media.c
 *
 * Run (example; must match the block design / device tree):
 *   ./besm6_ps_media --ctrl 0x43C00000 --media 0x1F000000 \
 *                    --image-dir /media/sd/besm6
 */

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

/* ------------------------------------------------------------------------- */
/* PL control register map (byte offsets; keep in sync with the SV file).    */
/* ------------------------------------------------------------------------- */
#define R_SYS_CTRL        0x000
#define R_SYS_STATUS      0x008
#define R_IRQ_MASK        0x010
#define R_IRQ_STATUS      0x018
#define R_RETIRED         0x020
#define R_CPU_KH          0x028
#define R_CPU_A           0x030
#define R_BOOT_K          0x038
#define R_BOOT_H          0x040
#define R_BOOT_LOAD       0x048
#define R_CHAR_DATA       0x050
#define R_CHAR_STATUS     0x058
#define R_CHAR_CLEAR      0x060
#define R_CMD_DOORBELL    0x068
#define R_CMD_STATUS      0x070
#define R_CMD_A           0x078
#define R_CMD_COUNT       0x080
#define R_MMU_ADDR        0x088
#define R_MMU_DATA        0x090
#define R_MMU_APPLY       0x098
#define R_MMU_CTRL        0x0A0
#define R_MEDIA_CFG       0x0A8
#define R_MEDIA_TAPE_ID   0x0B0
#define R_MEDIA_APPLY     0x0B8
#define R_MEDIA_ADDR      0x0C0
#define R_MEDIA_DATA      0x0C8
#define R_MEDIA_AUTOINC   0x0D0
#define R_MEM_ADDR        0x0D8
#define R_MEM_DATA        0x0E0
#define R_MEM_AUTOINC     0x0E8
#define R_FILE_REQ_INFO   0x0F0
#define R_FILE_REQ_DISC   0x0F8
#define R_FILE_REQ_NAME   0x100
#define R_FILE_RESP_INFO  0x108
#define R_FILE_RESP_OFF   0x110
#define R_FILE_STATUS     0x118
#define R_HEARTBEAT       0x130
#define R_PAGED_CTRL      0x140
#define R_PTE_ADDR        0x148
#define R_PTE_DATA        0x150
#define R_PTE_APPLY       0x158
#define R_RP_GROUP        0x160
#define R_RP_DATA         0x168
#define R_RP_APPLY        0x170
#define R_RZ_GROUP        0x178
#define R_RZ_DATA         0x180
#define R_RZ_APPLY        0x188
#define R_SWAP_DOORBELL   0x190
#define R_SWAP_STATUS     0x198
#define R_SWAP_CMD        0x1A0
#define R_SWAP_PAGE       0x1A8
#define R_FAULT_COUNT     0x1B0
#define R_VOL_BASE        0x200
#define VOL_STRIDE        0x20

/* SYS_STATUS bits. */
#define ST_BOOT_DONE      (1u << 0)
#define ST_BOOT_ERROR     (1u << 1)
#define ST_HALT           (1u << 2)
#define ST_TRAP           (1u << 3)
#define ST_UNSUPPORTED    (1u << 4)
#define ST_FILE_PENDING   (1u << 7)
#define ST_CMD_DOORBELL   (1u << 8)

/* Paged-MMU geometry (C#/media-compatible, docs/paging-swap.md). */
#define PAGE_WORDS        1024
#define SECTOR_WORDS      256
#define SD_SECTOR_BYTES   512
#define WORD_BYTES        6
#define PAGE_BYTES        (PAGE_WORDS * WORD_BYTES)      /* 6144 = 12*512 */
#define SECTOR_BYTES      (SECTOR_WORDS * WORD_BYTES)    /* 1536 =  3*512 */

/* Media address map (word addresses, see besm6_media). */
#define DRUM_BANKS        24
#define DRUM_WORDS        32768
#define DISK_ZONES        288
#define DISK_WORDS        (DISK_ZONES * PAGE_WORDS)
#define VOLUME_SLOTS      3
#define MEDIA_WORDS       (DRUM_BANKS * DRUM_WORDS + \
                           (VOLUME_SLOTS + 1) * DISK_WORDS)
#define MEDIA_BYTES       (MEDIA_WORDS * 8u)  /* 64-bit AXI slots */

struct regs {
    volatile uint64_t *p;
};

static struct regs ctrl;
static volatile uint8_t *media_ddr;
static uint64_t media_base;
static uint64_t ctrl_base;
static uint64_t media_size = MEDIA_BYTES;

static inline uint64_t rd64(uint32_t off)
{
    return ctrl.p[off / 8];
}

static inline void wr64(uint32_t off, uint64_t v)
{
    ctrl.p[off / 8] = v;
}

/* 48-bit word in the PL media DDR window (one 64-bit slot per word). */
static inline uint64_t media_get(uint32_t word)
{
    uint64_t v;
    memcpy(&v, media_ddr + (uint64_t)word * 8u, sizeof(v));
    return v & 0x0000FFFFFFFFFFFFull;
}

static inline void media_put(uint32_t word, uint64_t value)
{
    uint64_t v = value & 0x0000FFFFFFFFFFFFull;
    memcpy(media_ddr + (uint64_t)word * 8u, &v, sizeof(v));
}

/* ------------------------------------------------------------------------- */
/* Register helpers.                                                         */
/* ------------------------------------------------------------------------- */
static void set_volume(unsigned slot, uint64_t tape_id, int present, int writable,
                       unsigned zones)
{
    uint32_t base = R_VOL_BASE + slot * VOL_STRIDE;
    wr64(base + 0x00, tape_id & 0xFFFFFFFFull);
    wr64(base + 0x08, (tape_id >> 32) & 0xFFFFull);
    wr64(base + 0x10, (present ? 1u : 0u) | (writable ? 2u : 0u));
    wr64(base + 0x18, zones);
}

static void set_media_config(unsigned unit, uint64_t tape_id, int present,
                             int writable)
{
    wr64(R_MEDIA_CFG, (unit & 0x3Fu) | (present ? 0x40u : 0u) |
                      (writable ? 0x80u : 0u));
    wr64(R_MEDIA_TAPE_ID, tape_id);
    wr64(R_MEDIA_APPLY, 1);
}

static void pte_write(unsigned index, uint16_t pte)
{
    wr64(R_PTE_ADDR, index);
    wr64(R_PTE_DATA, pte);
    wr64(R_PTE_APPLY, 1);
}

static uint16_t pte_read(unsigned index)
{
    wr64(R_PTE_ADDR, index);
    return (uint16_t)rd64(R_PTE_DATA);
}

static void rp_import(unsigned group, uint64_t pack)
{
    wr64(R_RP_GROUP, group);
    wr64(R_RP_DATA, pack);
    wr64(R_RP_APPLY, 1);
}

static void rz_import(unsigned group, uint64_t mask)
{
    wr64(R_RZ_GROUP, group);
    wr64(R_RZ_DATA, mask);
    wr64(R_RZ_APPLY, 1);
}

/* PTE bit positions for PHYS_ADDR_W=15/16/17 (PPN_W=5/6/7). */
static unsigned ppn_w;
static unsigned pte_modified_bit(void) { return ppn_w + 5; }
static unsigned pte_present_bit(void)  { return ppn_w + 6; }

static int pte_is_modified(unsigned page)
{
    return (pte_read(page) >> pte_modified_bit()) & 1u;
}

static void pte_clear_modified(unsigned page)
{
    uint16_t pte = pte_read(page);
    pte &= (uint16_t)~(1u << pte_modified_bit());
    pte_write(page, pte);
}

/* ------------------------------------------------------------------------- */
/* Main-memory window: word-by-word page move (skeleton; no PL DMA engine).  */
/* ------------------------------------------------------------------------- */
static void mem_write_word(uint32_t word, uint64_t value)
{
    wr64(R_MEM_ADDR, word);
    wr64(R_MEM_DATA, value);
}

static uint64_t mem_read_word(uint32_t word)
{
    wr64(R_MEM_ADDR, word);
    return rd64(R_MEM_DATA) & 0x0000FFFFFFFFFFFFull;
}

/* ------------------------------------------------------------------------- */
/* SD/FAT backing files.                                                      */
/*                                                                            */
/* A real implementation uses FAT (FatFs on bare metal, or a mounted VFAT    */
/* directory under Linux).  This skeleton maps each image file to a packed   */
/* 6-byte/word stream and uses pread/pwrite for page and sector transfers.   */
/* ------------------------------------------------------------------------- */
static int sd_read_words(int fd, uint64_t byte_offset, uint32_t word_count,
                         uint64_t *dst_ddr_slots)
{
    uint8_t *packed = malloc((size_t)word_count * WORD_BYTES);
    ssize_t got;
    if (!packed) return -1;
    got = pread(fd, packed, (size_t)word_count * WORD_BYTES, (off_t)byte_offset);
    if (got != (ssize_t)(word_count * WORD_BYTES)) {
        free(packed);
        return -1;
    }
    for (uint32_t i = 0; i < word_count; i++) {
        uint64_t w = 0;
        for (int b = 0; b < WORD_BYTES; b++)
            w = (w << 8) | packed[(size_t)i * WORD_BYTES + b];
        dst_ddr_slots[i] = w & 0x0000FFFFFFFFFFFFull;
    }
    free(packed);
    return 0;
}

static int sd_write_words(int fd, uint64_t byte_offset, uint32_t word_count,
                          const uint64_t *src_ddr_slots)
{
    uint8_t *packed = malloc((size_t)word_count * WORD_BYTES);
    ssize_t put;
    if (!packed) return -1;
    for (uint32_t i = 0; i < word_count; i++) {
        uint64_t w = src_ddr_slots[i] & 0x0000FFFFFFFFFFFFull;
        for (int b = 0; b < WORD_BYTES; b++)
            packed[(size_t)i * WORD_BYTES + b] =
                (uint8_t)(w >> (8 * (WORD_BYTES - 1 - b)));
    }
    put = pwrite(fd, packed, (size_t)word_count * WORD_BYTES, (off_t)byte_offset);
    free(packed);
    return (put == (ssize_t)(word_count * WORD_BYTES)) ? 0 : -1;
}

/*
 * Swap one page (1024 words = 12 SD sectors) or one sector (256 words = 3 SD
 * sectors) between a backing file and PL main memory.
 *
 * direction: 0 = load SD -> memory, 1 = store memory -> SD.
 * The dirty write-back policy is software-owned: the caller checks the PTE
 * modified bit and passes clear_modified=1 after a successful store.
 */
static int swap_transfer(int fd, uint32_t vpage, int sector, int direction,
                         int clear_modified)
{
    uint32_t words = sector ? SECTOR_WORDS : PAGE_WORDS;
    uint32_t mem_base = vpage * PAGE_WORDS + (sector ? 0 : 0);
    uint64_t sd_offset = (uint64_t)vpage * PAGE_BYTES +
                         (sector ? 0 : 0);
    uint64_t *buf = calloc(words, sizeof(uint64_t));
    if (!buf) return -1;

    if (direction == 0) {
        if (sd_read_words(fd, sd_offset, words, buf) != 0) {
            free(buf);
            return -1;
        }
        for (uint32_t i = 0; i < words; i++)
            mem_write_word(mem_base + i, buf[i]);
        /* present=1, keep the rest of the PTE (ppn/permissions/status). */
        uint16_t pte = pte_read(vpage);
        pte |= (uint16_t)(1u << pte_present_bit());
        pte_write(vpage, pte);
    } else {
        for (uint32_t i = 0; i < words; i++)
            buf[i] = mem_read_word(mem_base + i);
        if (sd_write_words(fd, sd_offset, words, buf) != 0) {
            free(buf);
            return -1;
        }
        if (clear_modified)
            pte_clear_modified(vpage);
    }
    free(buf);
    return 0;
}

/* ------------------------------------------------------------------------- */
/* File-catalog mailbox.                                                      */
/* ------------------------------------------------------------------------- */
struct file_entry {
    uint64_t disc;
    uint64_t name;
    uint32_t offset_words;
    uint16_t zones;
    int writable;
};

/* Placeholder catalogue: fill from FAT in the real service. */
static const struct file_entry file_table[] = {
    /* { disc, name, offset_words, zones, writable } */
};

static void service_file_request(void)
{
    uint64_t info = rd64(R_FILE_REQ_INFO);
    uint64_t disc = rd64(R_FILE_REQ_DISC);
    uint64_t name = rd64(R_FILE_REQ_NAME);
    unsigned op = (info >> 1) & 3u;
    unsigned unit = (info >> 3) & 0x3Fu;
    uint32_t index = (info >> 9) & 0x1FFFFFFFu;
    unsigned zones = (info >> 38) & 0x3FFFu;
    unsigned write = info & 1u;
    int found = 0;
    uint32_t off = 0;
    unsigned slot = 0;
    unsigned slot_zones = 0;
    unsigned err = 0;

    (void)op; (void)unit; (void)index; (void)write; (void)zones;

    for (size_t i = 0; i < sizeof(file_table) / sizeof(file_table[0]); i++) {
        if (file_table[i].disc == disc && file_table[i].name == name) {
            off = file_table[i].offset_words;
            slot_zones = file_table[i].zones;
            found = 1;
            break;
        }
    }
    if (!found) err = 1; /* not found: media traps, no fabricated result */

    wr64(R_FILE_RESP_OFF, off);
    wr64(R_FILE_RESP_INFO,
         (uint64_t)1u |                                /* ack: always reply */
         (uint64_t)(found ? 2u : 0u) |                 /* slot_valid */
         ((uint64_t)(slot & 3u) << 2) |
         ((uint64_t)(err & 0x3Fu) << 4) |
         ((uint64_t)(slot_zones & 0x1FFu) << 10));
}

/* ------------------------------------------------------------------------- */
/* Service loop.                                                              */
/* ------------------------------------------------------------------------- */
static void service_loop(void)
{
    for (;;) {
        uint64_t st = rd64(R_SYS_STATUS);

        if (st & ST_FILE_PENDING)
            service_file_request();

        if (st & ST_CMD_DOORBELL) {
            uint64_t cmd = rd64(R_CMD_STATUS);
            unsigned opcode = (cmd >> 15) & 0x7Fu;
            unsigned ea = cmd & 0x7FFFu;
            fprintf(stderr, "PL command opcode=%u (0%o) ea=0x%04x\n",
                    opcode, opcode, ea);
            wr64(R_CMD_DOORBELL, 1); /* W1C */
        }

        /* Swap doorbell: page-fault or PS-requested E70 page move. */
        if (rd64(R_SWAP_STATUS) & (1ull << 22)) {
            uint64_t sw = rd64(R_SWAP_STATUS);
            unsigned cause = (unsigned)((sw >> 1) & 7u);
            unsigned vaddr = (unsigned)((sw >> 4) & 0x7FFFu);
            fprintf(stderr, "swap request cause=%u vaddr=0x%04x\n",
                    cause, vaddr);
            wr64(R_SWAP_DOORBELL, 1); /* W1C; policy is PS-owned */
        }

        usleep(1000);
    }
}

static void usage(const char *prog)
{
    fprintf(stderr,
            "usage: %s [--ctrl 0xADDR] [--media 0xADDR] [--media-size N]\n"
            "          [--image-dir DIR]\n", prog);
}

int main(int argc, char **argv)
{
    int mem_fd;
    uint64_t image_dir = 0; (void)image_dir;
    uint64_t phys_w = 15;

    ctrl_base = 0x43C00000ull;
    media_base = 0x1F000000ull;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--ctrl") && i + 1 < argc)
            ctrl_base = strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--media") && i + 1 < argc)
            media_base = strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--media-size") && i + 1 < argc)
            media_size = strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--phys-w") && i + 1 < argc)
            phys_w = strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--image-dir") && i + 1 < argc)
            i++; /* placeholder: mount/FAT path handled by the real service */
        else { usage(argv[0]); return 2; }
    }
    ppn_w = (phys_w == 17) ? 7u : (phys_w == 16) ? 6u : 5u;

    mem_fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mem_fd < 0) {
        perror("open /dev/mem");
        return 1;
    }
    void *c = mmap(NULL, 0x1000, PROT_READ | PROT_WRITE, MAP_SHARED,
                   mem_fd, (off_t)ctrl_base);
    if (c == MAP_FAILED) { perror("mmap ctrl"); close(mem_fd); return 1; }
    ctrl.p = (volatile uint64_t *)c;

    void *m = mmap(NULL, (size_t)media_size, PROT_READ | PROT_WRITE,
                   MAP_SHARED, mem_fd, (off_t)media_base);
    if (m == MAP_FAILED) { perror("mmap media"); munmap(c, 0x1000); close(mem_fd); return 1; }
    media_ddr = (volatile uint8_t *)m;

    fprintf(stderr,
            "BESM-6 PS media skeleton: ctrl=0x%llx media=0x%llx size=0x%llx "
            "PHYS_ADDR_W=%llu\n",
            (unsigned long long)ctrl_base, (unsigned long long)media_base,
            (unsigned long long)media_size, (unsigned long long)phys_w);

    /* Example: announce one writable catalog volume and one media unit. */
    set_volume(0, 0x000000000000ull, 1, 1, 288);
    set_media_config(24, 0x000000000000ull, 1, 1);

    service_loop();
    return 0;
}

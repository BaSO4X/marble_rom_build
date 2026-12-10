import re
import subprocess
import sys
import tempfile
from pathlib import Path


def function(text, name):
    match = re.search(r'^.*\b' + name + r'\([^;{]*\)\n\{', text, re.M)
    return text[match.start():text.index('\n}', match.end()) + 2]


source = Path(sys.argv[1])
old = (source / 'dsi_display.hfp-baseline').read_text()
new = (source / 'msm/dsi/dsi_display.c').read_text()
assert function(old, 'dsi_display_get_dfps_timing') == function(new, 'dsi_display_get_dfps_timing')
print('PASS original 30 Hz HFP calculation is byte-identical', flush=True)
mi = (source / 'msm/dsi/dsi_panel_mi.c').read_text()
parts = [function(mi, name) for name in ('dsi_panel_mi_track_doze_dbv', 'dsi_panel_mi_apply_doze',
          'dsi_panel_mi_aod_als_supported', 'dsi_panel_mi_aod_als_mode',
          'dsi_panel_mi_aod_als_ready', 'dsi_panel_mi_aod_als_limit',
          'dsi_panel_mi_aod_als_band', 'dsi_panel_mi_aod_als_set')]
stubs = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
#define U16_MAX UINT16_MAX
#define min_t(type, a, b) ((type)(a) < (type)(b) ? (type)(a) : (type)(b))
#define DSI_OP_VIDEO_MODE 0
#define SDE_MODE_DPMS_LP2 2
#define lockdep_assert_held(p) assert(*(p))
#define atomic_read(p) (*(p))
#define SDE_ATRACE_INT(k, v) ((void)(v))
#define DSI_ERR(...) ((void)0)
enum dsi_cmd_set_type {
    DSI_CMD_SET_MI_DOZE_LBM, DSI_CMD_SET_MI_DOZE_HBM, DSI_CMD_SET_NOLP,
    DSI_CMD_SET_MI_DOZE_HBM_NOLP, DSI_CMD_SET_MI_DOZE_LBM_NOLP,
};
enum dsi_panel_mi_doze { DSI_PANEL_MI_DOZE_OFF, DSI_PANEL_MI_DOZE_LBM, DSI_PANEL_MI_DOZE_HBM };
struct dsi_panel_mi {
    u32 aod_als_generation, doze_lbm_dbv, doze_hbm_dbv, doze_cmd_fps, lhbm_nits;
    u16 aod_als_ceiling;
    bool aod_als_lp2, doze, doze_fallback_active, hbm_active;
    bool doze_nolp;
    int batch, batch_doze_lbm[2];
    u32 doze_fallback_dbv[2], last_bl_lvl;
    enum dsi_panel_mi_doze doze_active;
};
struct mode_priv { struct { int count; } cmd_sets[2]; };
struct mode { struct { int refresh_rate; } timing; struct mode_priv *priv_info; };
struct dsi_panel {
    const char *name;
    struct dsi_panel_mi mi;
    struct mode *cur_mode;
    int panel_lock, panel_mode, power_mode, esd_recovery_pending;
    bool panel_initialized;
};
static int sent, reject, capped_writes;
static u32 capped_dbv;
static enum dsi_cmd_set_type command;
static int dsi_panel_tx_cmd_set(struct dsi_panel *panel, enum dsi_cmd_set_type type)
{
    assert(panel->cur_mode->timing.refresh_rate == 30);
    assert(type == DSI_CMD_SET_MI_DOZE_LBM || type == DSI_CMD_SET_MI_DOZE_HBM);
    ++sent;
    command = type;
    if (reject) return -EIO;
    return 0;
}
static int dsi_panel_mi_set_dbv_lp(struct dsi_panel *panel, u32 dbv)
{
    assert(panel->cur_mode->timing.refresh_rate == 30);
    ++capped_writes;
    capped_dbv = dbv;
    return reject ? -EIO : 0;
}
static void dsi_panel_mi_queue_dimming(struct dsi_panel *panel)
{ (void)panel; assert(!"no panel wake or normal dimming on the clean-room path"); }
static void dsi_panel_mi_update_cmd_set(struct dsi_panel *panel, enum dsi_cmd_set_type type,
                                       u8 reg, const u8 *val, int count)
{ (void)panel; (void)type; (void)reg; (void)val; (void)count; }
'''
tests = r'''
int main(void)
{
    struct mode_priv priv = {{{1}, {1}}};
    struct mode m = {{30}, &priv};
    struct dsi_panel p = {
        .name = "xiaomi 36 0d 0b video mode dsc dsi panel", .cur_mode = &m,
        .panel_lock = 1, .power_mode = SDE_MODE_DPMS_LP2, .panel_initialized = true,
        .mi = {.doze = true, .doze_cmd_fps = 30, .doze_lbm_dbv = 20,
               .doze_hbm_dbv = 180, .doze_active = DSI_PANEL_MI_DOZE_LBM},
    };
    dsi_panel_mi_aod_als_mode(&p, true);
    u32 generation = p.mi.aod_als_generation;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == 0);
    assert(command == DSI_CMD_SET_MI_DOZE_HBM && p.mi.doze_active == DSI_PANEL_MI_DOZE_HBM);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == 0 && sent == 1);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 0, 200) == 0 && sent == 2);
    assert(command == DSI_CMD_SET_MI_DOZE_LBM && p.mi.doze_active == DSI_PANEL_MI_DOZE_LBM);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 179) == -ERANGE);
    p.mi.lhbm_nits = 500;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -EAGAIN);
    p.mi.lhbm_nits = 0;
    p.esd_recovery_pending = 1;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -EAGAIN);
    p.esd_recovery_pending = 0;
    m.timing.refresh_rate = 120;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -EAGAIN);
    m.timing.refresh_rate = 30;
    dsi_panel_mi_aod_als_mode(&p, false);
    dsi_panel_mi_aod_als_mode(&p, true);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -ESTALE);
    generation = p.mi.aod_als_generation;
    p.power_mode = 0;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -EAGAIN);
    p.power_mode = SDE_MODE_DPMS_LP2;
    priv.cmd_sets[DSI_CMD_SET_MI_DOZE_HBM].count = 0;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -EOPNOTSUPP);
    assert(sent == 2);
    priv.cmd_sets[DSI_CMD_SET_MI_DOZE_HBM].count = 1;
    reject = 1;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == -EIO);
    assert(dsi_panel_mi_aod_als_band(&p) == 0);
    reject = 0;
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == 0);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 100) == -ERANGE);
    reject = 1;
    assert(dsi_panel_mi_aod_als_limit(&p, 100, true) == -EIO);
    assert(p.mi.doze_active == DSI_PANEL_MI_DOZE_HBM);
    reject = 0;
    assert(dsi_panel_mi_aod_als_limit(&p, 100, true) == 0);
    assert(p.mi.doze_active == DSI_PANEL_MI_DOZE_LBM && command == DSI_CMD_SET_MI_DOZE_LBM);
    assert(dsi_panel_mi_apply_doze(&p, DSI_PANEL_MI_DOZE_HBM, false, false) == 0);
    assert(p.mi.doze_active == DSI_PANEL_MI_DOZE_LBM);
    assert(dsi_panel_mi_aod_als_limit(&p, 10, true) == 0 && capped_dbv == 10 && capped_writes == 1);
    assert(dsi_panel_mi_aod_als_band(&p) == -EAGAIN);
    assert(dsi_panel_mi_aod_als_limit(&p, 0, true) == 0 && capped_dbv == 0 && capped_writes == 2);
    assert(dsi_panel_mi_aod_als_limit(&p, 200, true) == 0);
    assert(dsi_panel_mi_aod_als_band(&p) == 0 && command == DSI_CMD_SET_MI_DOZE_LBM);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == 0);
    p.mi.lhbm_nits = 500;
    int before = sent;
    assert(dsi_panel_mi_aod_als_limit(&p, 100, true) == 0 && sent == before);
    p.mi.lhbm_nits = 0;
    assert(dsi_panel_mi_apply_doze(&p, DSI_PANEL_MI_DOZE_HBM, false, false) == 0);
    assert(dsi_panel_mi_aod_als_band(&p) == 0);
    assert(dsi_panel_mi_aod_als_limit(&p, 200, false) == 0);
    assert(dsi_panel_mi_aod_als_set(&p, generation, 1, 200) == 0);
    before = sent;
    m.timing.refresh_rate = 120;
    assert(dsi_panel_mi_aod_als_limit(&p, 100, true) == 0 && sent == before);
    m.timing.refresh_rate = 30;
    assert(dsi_panel_mi_aod_als_limit(&p, 100, false) == 0 && sent == before);
    assert(dsi_panel_mi_aod_als_limit(&p, 100, true) == 0 && sent == before + 1);
    puts("PASS 30 Hz native band up/down, duplicate suppression, thermal cap, FOD, ESD,");
    puts("     120 Hz exclusion, stale generation, exit LP2, missing commands and send errors");
    puts("PASS active HBM thermal downgrade, DSI retry, sub-LBM/zero limits, restoration,");
    puts("     ordinary updates, FOD gating, refresh and VM ownership gating");
}
'''
with tempfile.TemporaryDirectory(prefix='marble-aod-panel-test-') as work:
    c = Path(work) / 'test.c'
    binary = Path(work) / 'test'
    c.write_text('\n'.join([stubs, *parts, tests]))
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', str(c), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)

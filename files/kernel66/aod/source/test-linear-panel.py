import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


here = Path(__file__).resolve().parent
source = Path(sys.argv[1]) / 'msm/dsi/dsi_panel_mi.c'
kernel = source.read_text()


def function(name):
    match = re.search(r'^.*\b' + name + r'\([^;{]*\)\n\{', kernel, re.M)
    return kernel[match.start():kernel.index('\n}', match.end()) + 2]


stubs = (here / 'test-panel.py').read_text().split("stubs = r'''", 1)[1].split("'''", 1)[0]
stubs = stubs.replace('u16 aod_als_ceiling;', 'u16 aod_als_ceiling, aod_als_dbv;\n    bool aod_als_override;')
stubs = stubs.replace('#define SDE_MODE_DPMS_LP2 2', '#define SDE_MODE_DPMS_LP1 1\n#define SDE_MODE_DPMS_LP2 2')
stubs = stubs.replace('assert(!"no panel wake or normal dimming on the clean-room path");', '')
stubs = stubs.replace('assert(type == DSI_CMD_SET_MI_DOZE_LBM || type == DSI_CMD_SET_MI_DOZE_HBM);', '')
names = ('dsi_panel_mi_track_doze_dbv', 'dsi_panel_mi_aod_write_dbv', 'dsi_panel_mi_apply_doze',
         'dsi_panel_mi_aod_als_supported', 'dsi_panel_mi_aod_als_mode', 'dsi_panel_mi_aod_als_pause',
         'dsi_panel_mi_aod_als_active',
         'dsi_panel_mi_aod_als_limit', 'dsi_panel_mi_aod_als_get_dbv', 'dsi_panel_mi_aod_als_set')
tests = r'''
int main(void)
{
    struct mode_priv priv = {{{1}, {1}}};
    struct mode mode = {{30}, &priv};
    struct dsi_panel p = {
        .name = "xiaomi 36 0d 0b video mode dsc dsi panel", .cur_mode = &mode,
        .panel_lock = 1, .power_mode = SDE_MODE_DPMS_LP2, .panel_initialized = true,
        .mi = {.doze = true, .doze_cmd_fps = 30, .doze_lbm_dbv = 20,
               .doze_hbm_dbv = 245, .doze_active = DSI_PANEL_MI_DOZE_LBM},
    };
    dsi_panel_mi_aod_als_mode(&p, true);
    u32 gen = p.mi.aod_als_generation;
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 20);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 19, 245) == -ERANGE);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 246, 245) == -ERANGE);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 20, 245) == 0);
    assert(dsi_panel_mi_apply_doze(&p, DSI_PANEL_MI_DOZE_HBM, false, false) == 0);
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 20 && capped_writes == 0 && sent == 0);
    for (unsigned int dbv = 28; dbv < 245; dbv += 8) {
        assert(dsi_panel_mi_aod_als_set(&p, gen, dbv, 245) == 0);
        assert(capped_dbv == dbv && dsi_panel_mi_aod_als_get_dbv(&p) == (int)dbv);
    }
    assert(dsi_panel_mi_aod_als_set(&p, gen, 245, 245) == 0);
    assert(capped_dbv == 245 && capped_writes == 29 && sent == 0);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 245, 245) == 0 && capped_writes == 29);
    assert(dsi_panel_mi_apply_doze(&p, DSI_PANEL_MI_DOZE_LBM, false, false) == 0);
    assert(capped_writes == 29 && sent == 0);
    reject = 1;
    assert(dsi_panel_mi_aod_als_limit(&p, 120, true) == -EIO);
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 245);
    reject = 0;
    assert(dsi_panel_mi_aod_als_set(&p, gen, 237, 245) == 0);
    assert(capped_dbv == 120 && dsi_panel_mi_aod_als_get_dbv(&p) == 120);
    puts("PASS failed thermal DSI cap recovers on the next generation-tagged write");
    assert(dsi_panel_mi_aod_als_limit(&p, 0, true) == 0);
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 0);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 8, 245) == -ERANGE);
    assert(dsi_panel_mi_aod_als_limit(&p, 245, true) == 0);
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 0);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 8, 245) == 0);
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 8);
    p.mi.lhbm_nits = 500;
    assert(dsi_panel_mi_aod_als_set(&p, gen, 16, 245) == -EAGAIN);
    p.mi.lhbm_nits = 0;
    p.esd_recovery_pending = 1;
    assert(dsi_panel_mi_aod_als_set(&p, gen, 16, 245) == -EAGAIN);
    p.esd_recovery_pending = 0;
    mode.timing.refresh_rate = 120;
    assert(dsi_panel_mi_aod_als_set(&p, gen, 16, 245) == -EAGAIN);
    mode.timing.refresh_rate = 30;
    assert(dsi_panel_mi_aod_als_set(&p, gen, 95, 245) == 0);
    int old_writes = capped_writes;
    dsi_panel_mi_aod_als_pause(&p);
    p.power_mode = SDE_MODE_DPMS_LP1;
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == -EAGAIN);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 103, 245) == -ESTALE);
    assert(dsi_panel_mi_apply_doze(&p, DSI_PANEL_MI_DOZE_LBM, false, false) == 0);
    assert(p.mi.aod_als_dbv == 96 && capped_writes == old_writes);
    assert(dsi_panel_mi_aod_als_limit(&p, 72, true) == 0);
    assert(capped_dbv == 72 && p.mi.aod_als_dbv == 73);
    assert(dsi_panel_mi_aod_als_limit(&p, 245, true) == 0);
    assert(capped_dbv == 72 && p.mi.aod_als_dbv == 73);
    dsi_panel_mi_aod_als_mode(&p, true);
    p.power_mode = SDE_MODE_DPMS_LP2;
    assert(dsi_panel_mi_aod_als_get_dbv(&p) == 72);
    puts("PASS AOD redraw preserves DBV; stale LP2 writes rejected and thermal cap applies in LP1");
    dsi_panel_mi_aod_als_mode(&p, false);
    dsi_panel_mi_aod_als_mode(&p, true);
    assert(dsi_panel_mi_aod_als_set(&p, gen, 16, 245) == -ESTALE);
    assert(dsi_panel_mi_apply_doze(&p, DSI_PANEL_MI_DOZE_LBM, false, false) == 0);
    assert(p.mi.aod_als_dbv == 0 && dsi_panel_mi_aod_als_get_dbv(&p) == 20);
    puts("PASS 29 DSI steps, failed-write readback, thermal clamp and recovery, FOD, 120 Hz and stale session");
    return 0;
}
'''

with TemporaryDirectory(prefix='marble-aod-linear-') as directory:
    root = Path(directory)
    test = root / 'replay.c'
    test.write_text(stubs + '\n'.join(map(function, names)) + tests)
    exe = root / 'replay'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', str(test), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)

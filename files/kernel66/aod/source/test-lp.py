from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


data = (Path(sys.argv[1]) / 'msm/dsi/dsi_panel.c').read_text()
start = data.index('int dsi_panel_set_lp1(')
end = data.index('int dsi_panel_set_nolp(', start)
stubs = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#define DSI_ERR(...) ((void)0)
#define DSI_CMD_SET_LP1 1
#define DSI_CMD_SET_LP2 2
#define SDE_MODE_DPMS_LP2 2
#define REGULATOR_MODE_IDLE 1
struct dsi_panel {
    int panel_lock, power_mode, power_info;
    bool panel_initialized, lp2;
};
static int last_cmd, cmd_result, doze_result, doze_calls;
static void mutex_lock(int *lock) { assert((*lock)++ == 0); }
static void mutex_unlock(int *lock) { assert(--*lock == 0); }
static void dsi_panel_mi_aod_als_mode(struct dsi_panel *p, bool lp2) { p->lp2 = lp2; }
static void dsi_panel_mi_aod_als_pause(struct dsi_panel *p) { p->lp2 = false; }
static bool dsi_panel_is_type_oled(struct dsi_panel *p) { return p->panel_initialized; }
static void dsi_pwr_panel_regulator_mode_set(int *p, const char *name, int mode)
{
    (void)p; (void)name; (void)mode;
}
static void dsi_panel_mi_leave_hbm(struct dsi_panel *p) { (void)p; }
static int dsi_panel_tx_cmd_set(struct dsi_panel *p, int cmd)
{
    assert(p->panel_lock == 1);
    last_cmd = cmd;
    return cmd_result;
}
static int dsi_panel_mi_set_doze(struct dsi_panel *p, bool apply)
{
    assert(p->panel_lock == 1 && apply);
    doze_calls++;
    return doze_result;
}
'''
test = r'''
int main(void)
{
    struct dsi_panel p = {.panel_initialized = true, .lp2 = true};
    cmd_result = -EIO;
    assert(dsi_panel_set_lp1(&p) == -EIO && last_cmd == DSI_CMD_SET_LP1);
    assert(!p.lp2 && !p.panel_lock && !doze_calls);
    assert(dsi_panel_set_lp2(&p) == -EIO && last_cmd == DSI_CMD_SET_LP2);
    assert(!p.lp2 && !p.panel_lock && !doze_calls);
    cmd_result = 0;
    doze_result = -EAGAIN;
    assert(dsi_panel_set_lp2(&p) == -EAGAIN && !p.lp2 && doze_calls == 1);
    doze_result = 0;
    assert(dsi_panel_set_lp2(&p) == 0 && p.lp2 && doze_calls == 2);
    assert(dsi_panel_set_lp1(&p) == 0 && !p.lp2 && doze_calls == 3);
    puts("PASS LP1 and LP2 return injected DSI errors; doze only follows transport success");
}
'''
with TemporaryDirectory(prefix='marble-lp-test-') as directory:
    path = Path(directory) / 'lp.c'
    exe = path.with_suffix('')
    path.write_text(stubs + data[start:end] + test)
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', str(path), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)

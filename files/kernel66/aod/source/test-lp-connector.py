from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


data = (Path(sys.argv[1])/'msm/sde/sde_connector.c').read_text()
start = data.index('int sde_connector_pre_kickoff(')
end = data.index('int sde_connector_prepare_commit(', start)
stubs = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#define DRM_MODE_CONNECTOR_DSI 16
#define SDE_ERROR(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define SDE_EVT32_VERBOSE(...) ((void)0)
struct dsi_display { bool queue_cmd_waits; };
struct sde_connector_state { int rois, hdr_meta; };
struct drm_connector { void *state; };
struct msm_display_kickoff_params { int *rois, *hdr_meta; };
struct sde_connector {
    struct drm_connector connector;
    void *display;
    int connector_type;
    struct {
        int (*pre_kickoff)(struct drm_connector *, void *,
                struct msm_display_kickoff_params *, bool);
    } ops;
};
#define to_sde_connector(c) ((struct sde_connector *)(c))
#define to_sde_connector_state(s) ((struct sde_connector_state *)(s))
static int dirty_rc, output_rc, calls;
static int _sde_connector_update_dirty_properties(struct drm_connector *connector)
{
    struct sde_connector *conn = to_sde_connector(connector);
    if (conn->connector_type == DRM_MODE_CONNECTOR_DSI)
        assert(((struct dsi_display *)conn->display)->queue_cmd_waits);
    return dirty_rc;
}
static int downstream(struct drm_connector *connector, void *display,
                      struct msm_display_kickoff_params *params, bool changed)
{
    assert(((struct dsi_display *)display)->queue_cmd_waits);
    assert(connector && params->rois && params->hdr_meta && changed);
    calls++;
    return output_rc;
}
'''
test = r'''
int main(void)
{
    struct dsi_display display = {};
    struct sde_connector_state state = {};
    struct sde_connector conn = {
        .connector = {.state = &state}, .display = &display,
        .connector_type = DRM_MODE_CONNECTOR_DSI, .ops = {.pre_kickoff = downstream},
    };
    dirty_rc = -EIO;
    assert(sde_connector_pre_kickoff(&conn.connector, true) == -EIO);
    assert(!display.queue_cmd_waits && calls == 0);
    dirty_rc = 0;
    output_rc = -EAGAIN;
    assert(sde_connector_pre_kickoff(&conn.connector, true) == -EAGAIN);
    assert(!display.queue_cmd_waits && calls == 1);
    output_rc = 0;
    assert(sde_connector_pre_kickoff(&conn.connector, true) == 0);
    assert(!display.queue_cmd_waits && calls == 2);
    conn.ops.pre_kickoff = NULL;
    assert(sde_connector_pre_kickoff(&conn.connector, true) == 0);
    assert(!display.queue_cmd_waits && calls == 2);
    conn.connector_type = 0;
    display.queue_cmd_waits = true;
    assert(sde_connector_pre_kickoff(&conn.connector, true) == 0);
    assert(display.queue_cmd_waits);
    puts("PASS DSI connector LP error, downstream error, success, absent callback and non-DSI exits");
}
'''
with TemporaryDirectory(prefix='marble-lp-connector-') as directory:
    path = Path(directory)/'lp.c'
    exe = path.with_suffix('')
    path.write_text(stubs + data[start:end] + test)
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', str(path), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)

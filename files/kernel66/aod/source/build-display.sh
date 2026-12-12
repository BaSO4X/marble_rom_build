#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 7 ]; then
    echo "Usage: $0 KERNEL_SRC KBUILD_OUT QCOM_OPENSOURCE DISPLAY_SRC CLANG_BIN BASELINE_KO OUTPUT_DIR" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd -P)
kernel=$(realpath "$1")
out=$(realpath "$2")
qcom=$(realpath "$3")
display=$(realpath "$4")
clang=$(realpath "$5")
stock=$(realpath "$6")
release=$(realpath -m "$7")
mkdir -p "$release"
work=$(mktemp -d "$qcom/display-marble-aod.XXXXXXXX")
trap 'case "$work" in "$qcom"/display-marble-aod.*) rm -rf --one-file-system -- "$work" ;; esac' EXIT

export PATH="$clang:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1795089600 KBUILD_BUILD_USER=build KBUILD_BUILD_HOST=marble
tar -C "$display" --exclude=.git --exclude='*.o' --exclude='*.ko' --exclude='*.mod*' \
    --exclude='.*.cmd' --exclude='Module.symvers' --exclude='modules.order' -cf - . | tar -C "$work" -xf -

apply() {
    git -C "$work" apply --check "$1"
    git -C "$work" apply "$1"
}

# The same recipe accepts the unmodified public tree or the archived ALS-only tree.
als="$here/base/als"
als_files=(dsi_display_legacy_als.c dsi_display_legacy_als.h dsi_display_legacy_als_abi.h)
if git -C "$work" apply --reverse --check "$als/display-hooks.patch" 2>/dev/null; then
    for file in "${als_files[@]}"; do cmp "$als/$file" "$work/msm/dsi/$file"; done
else
    apply "$als/display-hooks.patch"
    for file in "${als_files[@]}"; do install -m 0644 "$als/$file" "$work/msm/dsi/$file"; done
fi
apply "$here/base/sixzone-v17.patch"
apply "$here/patches/m16t-doze-dbv-mode.patch"
apply "$here/patches/m16t-30hz-horizontal-porch.patch"
cp "$work/msm/dsi/dsi_display.c" "$work/dsi_display.hfp-baseline"
apply "$here/patches/marble-aod-als.patch"
apply "$here/patches/marble-aod-thermal-limit.patch"
python3 -B "$here/test-panel.py" "$work"
apply "$here/patches/marble-aod-linear.patch"
apply "$here/patches/marble-aod-redraw.patch"
apply "$here/patches/marble-aod-error-recovery.patch"
apply "$here/patches/marble-aod-pre-kickoff.patch"
apply "$here/patches/marble-cwb-wb2.patch"
apply "$here/patches/worker-rollback.patch"
python3 -B "$here/test-linear-panel.py" "$work"
python3 -B "$here/test-lp.py" "$work"
python3 -B "$here/test-lp-connector.py" "$work"
if [ "${MARBLE_AOD_CHECK_ONLY:-0}" = 1 ]; then exit 0; fi
python3 -B "$here/verify-inputs.py" "$kernel" "$out" "$qcom" "$clang"

dependencies=(
    "$qcom/mmrm-driver/Module.symvers"
    "$qcom/securemsm-kernel/Module.symvers"
    "$qcom/synx-kernel-v1/Module.symvers"
    "$qcom/mm-drivers/sync_fence/Module.symvers"
    "$qcom/mm-drivers/msm_ext_display/Module.symvers"
)
for file in "$out/Module.symvers" "$out/vmlinux" "${dependencies[@]}"; do test -s "$file"; done
work_relative=$(realpath --relative-to="$out" "$work")
source_root=$(dirname "$kernel")
display_path=/usr/src/marble/qcom/display-drivers
source_flags="-ffile-prefix-map=$source_root=/usr/src/marble -ffile-prefix-map=$work_relative=$display_path -ffile-prefix-map=$work=$display_path -fdebug-compilation-dir=/usr/src/marble"
make -C "$kernel" O="$out" ARCH=arm64 LLVM=1 LLVM_IAS=1 LOCALVERSION= \
    CC="$clang/clang" LD="$clang/ld.lld" -j2 M="$work" KERNEL_SRC="$kernel" \
    "KBUILD_EXTRA_SYMBOLS=${dependencies[*]}" DISPLAY_ROOT="$work" CONFIG_DRM_MSM=m MARBLE_LEGACY_ALS=y \
    "KCFLAGS=$source_flags" \
    modules > "$release/display-build.log" 2>&1 || { tail -60 "$release/display-build.log"; exit 1; }

candidate="$work/msm_drm.ko"
llvm-strip --strip-debug -o "$candidate" "$work/msm/msm_drm.ko"
for field in name vermagic depends softdep; do
    test "$(modinfo -F "$field" "$candidate")" = "$(modinfo -F "$field" "$stock")"
done
python3 -B "$here/verify-abi.py" "$stock" "$candidate" "$out/Module.symvers" "${dependencies[@]}"
python3 -B "$here/verify-layout.py" "$out/vmlinux" "$stock" "$candidate"
if [ -n "${MARBLE_SIGN_KEY:-}${MARBLE_SIGN_CERT:-}" ]; then
    : "${MARBLE_SIGN_KEY:?Module signing key is required}"
    : "${MARBLE_SIGN_CERT:?Module signing certificate is required}"
    python3 -B "$here/verify-module-signature.py" "$MARBLE_SIGN_CERT" "$stock"
    "$out/scripts/sign-file" sha256 "$MARBLE_SIGN_KEY" "$MARBLE_SIGN_CERT" "$candidate"
    python3 -B "$here/verify-module-signature.py" "$MARBLE_SIGN_CERT" "$candidate"
    install -m 0644 "$candidate" "$release/msm_drm.ko"
else
    install -m 0644 "$candidate" "$release/msm_drm.unsigned.ko"
fi

#!/bin/bash

URL="$1"              # 移植包下载地址
VENDOR_URL="$2"       # 底包下载地址
GITHUB_ENV="$3"       # 输出环境变量
GITHUB_WORKSPACE="$4" # 工作目录
ANDROID_NDK="${5:-}"  # Android NDK 路径
CARGO="${6:-cargo}"   # Rust Cargo 路径

Red='\033[1;31m'    # 粗体红色
Yellow='\033[1;33m' # 粗体黄色
Blue='\033[1;34m'   # 粗体蓝色
Green='\033[1;32m'  # 粗体绿色

device=marble # 设备代号

# 移植包 OS 版本号
port_os_version=$(echo "$URL" | awk -F'/' '{print $(NF-1)}')
# 移植包 zip 名称
port_zip_name=$(echo "$URL" | awk -F'/' '{print $NF}' | awk -F'?' '{print $1}')
# 底包 OS 版本号
vendor_os_version=$(echo "$VENDOR_URL" | awk -F'/' '{print $(NF-1)}')
# 底包 zip 名称
vendor_zip_name=$(echo "$VENDOR_URL" | awk -F'/' '{print $NF}' | awk -F'?' '{print $1}')
# Android 版本号
android_version=$(echo "$URL" | grep -oE '-user-[0-9]+' | grep -oE '[0-9]+')
build_time=$(date) && build_utc=$(date -d "$build_time" +%s)   # 构建时间

magiskboot="$GITHUB_WORKSPACE"/tools/magiskboot
a7z="$GITHUB_WORKSPACE"/tools/7zzs
ksud="$GITHUB_WORKSPACE"/tools/lkm_patch/ksud
payload_extract="$GITHUB_WORKSPACE"/tools/payload_extract
mke2fs="$GITHUB_WORKSPACE"/tools/mke2fs
e2fsdroid="$GITHUB_WORKSPACE"/tools/e2fsdroid
erofs_extract="$GITHUB_WORKSPACE"/tools/extract.erofs
erofs_mkfs="$GITHUB_WORKSPACE"/tools/mkfs.erofs
lpmake="$GITHUB_WORKSPACE"/tools/lpmake

mkdir -p "$GITHUB_WORKSPACE"/tools
mkdir -p "$GITHUB_WORKSPACE"/firmware
mkdir -p "$GITHUB_WORKSPACE"/files

chmod -R 755 "$GITHUB_WORKSPACE"/tools
chmod -R 755 "$GITHUB_WORKSPACE"/firmware
chmod -R 755 "$GITHUB_WORKSPACE"/files


Start_Time() {
  Start_s=$(date +%s)
  Start_ns=$(date +%N)
}

End_Time() {
  local End_s End_ns time_s time_ns
  End_s=$(date +%s)
  End_ns=$(date +%N)
  time_s=$((10#$End_s - 10#$Start_s))
  time_ns=$((10#$End_ns - 10#$Start_ns))
  if ((time_ns < 0)); then
    ((time_s--))
    ((time_ns += 1000000000))
  fi
 
  local ns ms sec min hour
  ns=$((time_ns % 1000000))
  ms=$((time_ns / 1000000))
  sec=$((time_s % 60))
  min=$((time_s / 60 % 60))
  hour=$((time_s / 3600))

  if ((hour > 0)); then
    echo -e "${Green}- 本次$1用时: ${Blue}$hour小时$min分$sec秒$ms毫秒"
  elif ((min > 0)); then
    echo -e "${Green}- 本次$1用时: ${Blue}$min分$sec秒$ms毫秒"
  elif ((sec > 0)); then
    echo -e "${Green}- 本次$1用时: ${Blue}$sec秒$ms毫秒"
  elif ((ms > 0)); then
    echo -e "${Green}- 本次$1用时: ${Blue}$ms毫秒"
  else
    echo -e "${Green}- 本次$1用时: ${Blue}$ns纳秒"
  fi
}

append_vendor_metadata() {
  local metadata_line="$1"
  local metadata_file="$2"
  if ! sudo grep -Fqx "$metadata_line" "$metadata_file"; then
    printf '%s\n' "$metadata_line" | sudo tee -a "$metadata_file" >/dev/null || return 1
  fi
}

### 系统包下载
echo -e "${Red}- 开始下载系统包"
Start_Time
aria2c -x16 -j$(nproc) -U "Mozilla/5.0" -d "$GITHUB_WORKSPACE" ${VENDOR_URL} &
aria2c -x16 -j$(nproc) -U "Mozilla/5.0" -d "$GITHUB_WORKSPACE" ${URL} &
wait
End_Time 下载系统包
### 系统包下载结束

### 解包
echo -e "${Red}- 开始解压系统包"
mkdir -p "$GITHUB_WORKSPACE"/vendor_zip
mkdir -p "$GITHUB_WORKSPACE"/port_zip
mkdir -p "$GITHUB_WORKSPACE"/images/config
mkdir -p "$GITHUB_WORKSPACE"/super
mkdir -p "$GITHUB_WORKSPACE"/Extra_dir
mkdir -p "$GITHUB_WORKSPACE"/zip

echo -e "${Yellow}- 开始解压底包"
Start_Time
$a7z x "$GITHUB_WORKSPACE"/${vendor_zip_name} -o"$GITHUB_WORKSPACE"/vendor_zip payload.bin >/dev/null
rm -rf "$GITHUB_WORKSPACE"/${vendor_zip_name}
End_Time 解压底包

echo -e "${Red}- 开始解底包 Payload"
$payload_extract -s -o "$GITHUB_WORKSPACE"/firmware/images -i "$GITHUB_WORKSPACE"/vendor_zip/payload.bin -X abl,aop,aop_config,bluetooth,boot,cpucp,devcfg,dsp,dtbo,featenabler,hyp,keymaster,modem,qupfw,shrm,tz,uefi,uefisecapp,vendor_boot,xbl,xbl_config,xbl_ramdump,vbmeta,vbmeta_system -T0
$payload_extract -s -o "$GITHUB_WORKSPACE"/Extra_dir -i "$GITHUB_WORKSPACE"/vendor_zip/payload.bin -X vendor,odm,vendor_dlkm -T0
sudo rm -rf "$GITHUB_WORKSPACE"/vendor_zip/payload.bin

echo -e "${Yellow}- 开始解压移植包"
Start_Time
$a7z x "$GITHUB_WORKSPACE"/${port_zip_name} -o"$GITHUB_WORKSPACE"/port_zip payload.bin >/dev/null
rm -rf "$GITHUB_WORKSPACE"/${port_zip_name}
End_Time 解压移植包

echo -e "${Red}- 开始解移植包 Payload"
$payload_extract -s -o "$GITHUB_WORKSPACE"/Extra_dir -i "$GITHUB_WORKSPACE"/port_zip/payload.bin -X mi_ext,product,system,system_ext -T0
sudo rm -rf "$GITHUB_WORKSPACE"/port_zip/payload.bin

echo -e "${Red}- 开始分解Images"
for i in system_ext vendor mi_ext system product odm vendor_dlkm; do
  echo -e "${Yellow}- 正在分解底包: $i.img"
  cd "$GITHUB_WORKSPACE"/images
  sudo $erofs_extract -i "$GITHUB_WORKSPACE"/Extra_dir/$i.img -x -s
  rm -rf "$GITHUB_WORKSPACE"/Extra_dir/$i.img
done
# 去除 AVB2.0 校验
echo -e "${Red}- 去除 AVB2.0 校验"
"$GITHUB_WORKSPACE"/tools/vbmeta-disable-verification "$GITHUB_WORKSPACE"/firmware/images/vbmeta.img
"$GITHUB_WORKSPACE"/tools/vbmeta-disable-verification "$GITHUB_WORKSPACE"/firmware/images/vbmeta_system.img
### 解包结束

### 写入变量
echo -e "${Red}- 开始写入变量"
# 构建日期
echo "build_time=$build_time" >>$GITHUB_ENV
echo -e "${Blue}- 构建日期: $build_time"
# 移植包机型信息
model=$(echo "$port_zip_name" | cut -d'-' -f1)
echo "model=$model" >> $GITHUB_ENV
echo -e "${Blue}- 移植包机型: $model"
# 移植包版本
echo "port_os_version=$port_os_version" >>$GITHUB_ENV
echo -e "${Blue}- 移植包版本: $port_os_version"
# 底包版本
echo "vendor_os_version=$vendor_os_version" >>$GITHUB_ENV
# 移植包安全补丁
system_build_prop=$(find "$GITHUB_WORKSPACE"/images/system/system/ -maxdepth 1 -type f -name "build.prop" | head -n 1)
port_security_patch=$(grep "ro.build.version.security_patch=" "$system_build_prop" | awk -F "=" '{print $2}')
echo -e "${Blue}- 移植包安全补丁版本: $port_security_patch"
echo "port_security_patch=$port_security_patch" >>$GITHUB_ENV
# 底包安全补丁
vendor_build_prop=$GITHUB_WORKSPACE/images/vendor/build.prop
vendor_security_patch=$(grep "ro.vendor.build.security_patch=" "$vendor_build_prop" | awk -F "=" '{print $2}')
echo -e "${Blue}- 底包安全补丁版本: $vendor_security_patch"
echo "vendor_security_patch=$vendor_security_patch" >>$GITHUB_ENV
# 移植包基线版本
port_base_line=$(grep "ro.system.build.id=" "$system_build_prop" | awk -F "=" '{print $2}')
echo -e "${Blue}- 移植包基线版本: $port_base_line"
echo "port_base_line=$port_base_line" >>$GITHUB_ENV
# 底包vendor基线版本
vendor_base_line=$(grep "ro.vendor.build.id=" "$vendor_build_prop" | awk -F "=" '{print $2}')
echo -e "${Blue}- 底包vendor基线版本: $vendor_base_line"
echo "vendor_base_line=$vendor_base_line" >>$GITHUB_ENV
# 增量版本号
mi_ext_build_prop=$GITHUB_WORKSPACE/images/mi_ext/etc/build.prop
incremental_version=$(grep "ro.mi.xms.version.incremental=" "$mi_ext_build_prop" | awk -F "=" '{print $2}')
echo -e "${Blue}- 增量版本号: $incremental_version"
echo "incremental_version=$incremental_version" >>$GITHUB_ENV
### 写入变量结束

### 功能修复
echo -e "${Red}- 开始功能修复"
Start_Time
# 精简apk
echo "精简apk"
rm -rf "$GITHUB_WORKSPACE"/images/product/app/AnalyticsCore
rm -rf "$GITHUB_WORKSPACE"/images/product/app/BSGameCenter
rm -rf "$GITHUB_WORKSPACE"/images/product/app/HybridPlatform
rm -rf "$GITHUB_WORKSPACE"/images/product/app/MiTrustService
rm -rf "$GITHUB_WORKSPACE"/images/product/app/subscreencenter
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/OS2VipAccount
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/OS4VipAccount
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/SmartHome
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/BaiduIME
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/Health
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/iFlytekIME
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIGalleryLockscreen
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIpay
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MiShop
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIDuokanReader
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIEmail
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIGameCenter
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIHuanji
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIMusicT
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUINewHome_Removable
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIVideo
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIVirtualSim
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MIUIYoupin
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/MiRadio
rm -rf "$GITHUB_WORKSPACE"/images/product/data-app/TinyGame
rm -rf "$GITHUB_WORKSPACE"/images/product/priv-app/MiniGameService
rm -rf "$GITHUB_WORKSPACE"/images/product/priv-app/MIUIBrowser
rm -rf "$GITHUB_WORKSPACE"/images/product/priv-app/MiuiCamera
rm -rf "$GITHUB_WORKSPACE"/images/product/pangu/system/app/Nfc_st
rm -rf "$GITHUB_WORKSPACE"/images/mi_ext/product/ai/taiyi
echo "精简apk完成"
echo "当前机型为 $model"
# 替换文件
echo "正在复制文件..."
mkdir -p "$GITHUB_WORKSPACE"/images
\cp -rf "$GITHUB_WORKSPACE"/files/common/* "$GITHUB_WORKSPACE"/images/
echo "处理build.prop"
cat "$GITHUB_WORKSPACE"/files/build.prop >> "$GITHUB_WORKSPACE"/images/mi_ext/etc/build.prop
#为6.7版本相机添加START_TASKS_FROM_RECENTS权限
echo -e "${Red}- 开始为6.7版本相机添加START_TASKS_FROM_RECENTS权限${NC}"
privapp_xml="$GITHUB_WORKSPACE"/images/product/etc/permissions/privapp-permissions-product.xml
if [ -f "$privapp_xml" ] && ! sed -n '/<privapp-permissions package="com.android.camera">/,/<\/privapp-permissions>/p' "$privapp_xml" | grep -qF 'START_TASKS_FROM_RECENTS'; then
    sed -i '/<privapp-permissions package="com.android.camera">/,/<\/privapp-permissions>/{
        /<\/privapp-permissions>/i\      <permission name="android.permission.START_TASKS_FROM_RECENTS" />
    }' "$privapp_xml"
    echo -e "${Green}- 已为6.7版本相机添加START_TASKS_FROM_RECENTS权限${NC}"
else
    echo -e "${Yellow}- 跳过: XML文件不存在或START_TASKS_FROM_RECENTS权限已存在${NC}"
fi
#关闭AI键快捷方式
echo -e "${Red}- 开始关闭AI键快捷方式${NC}"
device_features_xml="$GITHUB_WORKSPACE"/images/mi_ext/product/etc/cust_features/device_features.xml
if [ -f "$device_features_xml" ] && grep -qF '<bool name="input_shortcut_support_ai_key">true</bool>' "$device_features_xml"; then
    sed -i 's#<bool name="input_shortcut_support_ai_key">true</bool>#<bool name="input_shortcut_support_ai_key">false</bool>#' "$device_features_xml"
    echo -e "${Green}- 已将input_shortcut_support_ai_key设置为false${NC}"
else
    echo -e "${Yellow}- 跳过: 未找到相关内容${NC}"
fi
# 下载大文件
curl -s https://api.github.com/repos/BaSO4X/Backup/releases/tags/backup | grep -o 'https://[^"]*com\.android\.vndk\.v30\.apex' | xargs -I {} aria2c -x16 -s16 -o com.android.vndk.v30.apex {} -d "${GITHUB_WORKSPACE}/images/system_ext/apex"
curl -s https://api.github.com/repos/BaSO4X/Backup/releases/tags/12t | grep -o 'https://[^"]*MiuiCamera\.apk' | xargs -I {} aria2c -x16 -s16 -o MiuiCamera.apk {} -d "${GITHUB_WORKSPACE}/images/product/priv-app/MiuiCamera"
# VkPipelineCache正确生成缓存
echo "(allow graphicsengine hwservicemanager_prop (file (read getattr map open)))" | sudo tee -a "$GITHUB_WORKSPACE"/images/system_ext/etc/selinux/system_ext_sepolicy.cil
# 更换GPU驱动
echo "开始更换GPU驱动"
mkdir -p "$GITHUB_WORKSPACE"/images
\cp -rf "$GITHUB_WORKSPACE"/files/gpu_drivers/* "$GITHUB_WORKSPACE"/images/
# GPU 驱动的 SELinux 上下文与文件权限（列表见 files/vendor_file_contexts、files/vendor_fs_config）
echo "处理GPU驱动file_contexts与fs_config"
sudo tee -a "$GITHUB_WORKSPACE"/images/config/vendor_file_contexts < "$GITHUB_WORKSPACE"/files/vendor_file_contexts >/dev/null
sudo tee -a "$GITHUB_WORKSPACE"/images/config/vendor_fs_config < "$GITHUB_WORKSPACE"/files/vendor_fs_config >/dev/null
# 更换 6.6 内核（文件树由 tools/unpack_kernel66.py 从 6.6 发行包还原）
echo "开始更换 6.6 内核"
k66="$GITHUB_WORKSPACE"/files/kernel66
if [[ ! -f "$k66"/manifest.json ]]; then
  echo -e "${Red}- 缺少 files/kernel66，请先运行 tools/unpack_kernel66.py"
  exit 1
fi
# 超过 GitHub 单文件限制的模块从 Release 补拉
big_wifi="$k66"/vendor_dlkm/lib/modules/qca_cld3_qca6490.ko
if [[ ! -f "$big_wifi" ]]; then
  echo -e "${Yellow}- 下载 qca_cld3_qca6490.ko"
  curl -s https://api.github.com/repos/BaSO4X/Backup/releases/tags/marble66 \
    | grep -o 'https://[^"]*qca_cld3_qca6490\.ko' \
    | xargs -I {} aria2c -x16 -s16 -o qca_cld3_qca6490.ko {} -d "$(dirname "$big_wifi")" || exit 1
  [[ -f "$big_wifi" ]] || { echo -e "${Red}- qca_cld3_qca6490.ko 下载失败"; exit 1; }
fi
# 先删：底包 5.10 遗留模块不能与 6.6 混跑
while IFS=$'\t' read -r del_part del_rel; do
  [[ -n "$del_part" ]] || continue
  sudo rm -f "$GITHUB_WORKSPACE/images/$del_part/$del_rel"
done < "$k66"/delete-manifest.txt
# 再铺 vendor 与 vendor_dlkm
\cp -rf "$k66"/vendor/* "$GITHUB_WORKSPACE"/images/vendor/
\cp -rf "$k66"/vendor_dlkm/* "$GITHUB_WORKSPACE"/images/vendor_dlkm/
# 新增 .so 的 SELinux 标签（替换件继承底包既有元数据，不在此处追加）
sudo tee -a "$GITHUB_WORKSPACE"/images/config/vendor_file_contexts >/dev/null <<'EOF'
/vendor/lib64/android\.hardware\.common-V2-ndk\.so u:object_r:same_process_hal_file:s0
/vendor/lib64/libmrpc_heap\.so u:object_r:same_process_hal_file:s0
/vendor/lib64/vendor\.qti\.hardware\.dsp-V1-ndk\.so u:object_r:same_process_hal_file:s0
/vendor/lib64/libmarble_touch_compat\.so u:object_r:vendor_file:s0
/vendor/lib64/libmb_blfix\.so u:object_r:vendor_file:s0
/vendor/lib64/libmink_marble_66\.so u:object_r:vendor_file:s0
/vendor/lib/modules/.* u:object_r:vendor_file:s0
EOF
sudo tee -a "$GITHUB_WORKSPACE"/images/config/vendor_fs_config >/dev/null <<'EOF'
vendor/lib64/android.hardware.common-V2-ndk.so 0 0 0644
vendor/lib64/libmrpc_heap.so 0 0 0644
vendor/lib64/vendor.qti.hardware.dsp-V1-ndk.so 0 0 0644
vendor/lib64/libmarble_touch_compat.so 0 0 0644
vendor/lib64/libmb_blfix.so 0 0 0644
vendor/lib64/libmink_marble_66.so 0 0 0644
vendor/lib/modules/.* 0 0 0644
EOF
# dtbo 与 recovery 直接覆盖（recovery 必须用 6.6 配套的 Skyward）
sudo cp -f "$k66"/dtbo.img "$GITHUB_WORKSPACE"/firmware/images/dtbo.img
sudo cp -f "$k66"/recovery.img "$GITHUB_WORKSPACE"/firmware/images/recovery.img
# boot：换内核。实测 boot.img 不含 bootconfig，无需处理
echo -e "${Yellow}- 重建 boot.img"
boot_work="$GITHUB_WORKSPACE"/boot_work
rm -rf "$boot_work" && mkdir -p "$boot_work"
cd "$boot_work"
$magiskboot unpack "$GITHUB_WORKSPACE"/firmware/images/boot.img >/dev/null || exit 1
cp -f "$k66"/boot/kernel ./kernel || exit 1
# repack 默认输出 new-boot.img，需显式指定目标
$magiskboot repack "$GITHUB_WORKSPACE"/firmware/images/boot.img \
  "$boot_work"/boot.new.img >/dev/null || exit 1
sudo cp -f "$boot_work"/boot.new.img "$GITHUB_WORKSPACE"/firmware/images/boot.img || exit 1
if ! grep -aq 'Linux version 6\.6\.' "$GITHUB_WORKSPACE"/firmware/images/boot.img; then
  echo -e "${Red}- boot.img 内未找到 6.6 内核版本串"
  exit 1
fi
cd "$GITHUB_WORKSPACE"
rm -rf "$boot_work"
# vendor_boot：按清单增删 ramdisk 内模块，换内嵌 DTB，并清 bootconfig 诊断项
echo -e "${Yellow}- 重建 vendor_boot.img"
vb_work="$GITHUB_WORKSPACE"/vb_work
rm -rf "$vb_work" && mkdir -p "$vb_work"
cd "$vb_work"
$magiskboot unpack "$GITHUB_WORKSPACE"/firmware/images/vendor_boot.img >/dev/null || exit 1
# 实测 vendor_boot 解包后 cpio 位于 vendor_ramdisk/ramdisk.cpio
vb_cpio="$vb_work"/vendor_ramdisk/ramdisk.cpio
if [[ ! -f "$vb_cpio" ]]; then
  echo -e "${Red}- 未找到 vendor_ramdisk/ramdisk.cpio"
  exit 1
fi
# 生成 cpio 操作清单：ENTRY 用 ramdisk 内完整相对路径，MODE 只用权限位
python3 - "$k66"/manifest.json "$k66"/delete-manifest.txt \
  "$k66"/vendor_boot > "$vb_work"/cpio_ops.txt <<'PY'
import json, os, sys

manifest = json.load(open(sys.argv[1], encoding='utf-8'))
delete_manifest = sys.argv[2]
vb_root = sys.argv[3]

for line in open(delete_manifest, encoding='utf-8'):
    line = line.rstrip('\n')
    if not line:
        continue
    part, rel = line.split('\t', 1)
    if part != 'vendor_boot':
        continue
    print('rm %s' % rel)

for rel, v in sorted(manifest['partitions']['vendor_boot'].items()):
    src = os.path.join(vb_root, rel)
    if not os.path.isfile(src):
        sys.exit('缺少 vendor_boot 文件: %s' % rel)
    perm = int(v['mode'], 8) & 0o7777
    print('add %o %s %s' % (perm, rel, src))
PY
# 一次性传入全部命令；magiskboot 要求每条命令是单个参数
mapfile -t cpio_ops < "$vb_work"/cpio_ops.txt
$magiskboot cpio "$vb_cpio" "${cpio_ops[@]}" >"$vb_work"/cpio.log 2>&1 || exit 1
vb_removed=$(grep -c 'Removed entry' "$vb_work"/cpio.log)
vb_added=$(grep -c 'Add file' "$vb_work"/cpio.log)
echo -e "${Blue}- vendor_boot ramdisk: 删除 $vb_removed 条, 写入 $vb_added 条"
# 清掉 5.10 遗留的 bootconfig 诊断项（若存在）
if [[ -f "$vb_work"/bootconfig ]]; then
  sed -i '/kernel\.log_buf_len/d; /kernel\.qseecom_dlkm\.dyndbg/d' "$vb_work"/bootconfig
fi
cp -f "$k66"/dtb "$vb_work"/dtb || exit 1
$magiskboot repack "$GITHUB_WORKSPACE"/firmware/images/vendor_boot.img \
  "$vb_work"/vendor_boot.new.img >/dev/null || exit 1
sudo cp -f "$vb_work"/vendor_boot.new.img "$GITHUB_WORKSPACE"/firmware/images/vendor_boot.img || exit 1
cd "$GITHUB_WORKSPACE"
rm -rf "$vb_work"
echo -e "${Green}- 6.6 内核与驱动替换完成"
# 将底包的 legacy Consumer IR 模块接入 Android 17 AIDL framework
echo -e "${Red}- 添加 Consumer IR AIDL 适配服务"
consumer_ir_dir="$GITHUB_WORKSPACE"/tools/consumer_ir_aidl
consumer_ir_binary="$GITHUB_WORKSPACE"/images/vendor/bin/hw/android.hardware.ir@1.0-service
consumer_ir_rc="$GITHUB_WORKSPACE"/images/vendor/etc/init/android.hardware.ir@1.0-service.rc
consumer_ir_manifest=$(sudo find \
  "$GITHUB_WORKSPACE"/images/vendor/etc/vintf \
  "$GITHUB_WORKSPACE"/images/odm/etc/vintf \
  -maxdepth 1 -type f -name "manifest_${device}.xml" -print -quit)
if ! sudo "$consumer_ir_dir"/build.sh "$ANDROID_NDK" "$consumer_ir_binary"; then
  echo -e "${Red}- Consumer IR AIDL 服务编译失败"
  exit 1
fi
if ! sudo cp -f "$consumer_ir_dir"/android.hardware.ir-service.marble.rc "$consumer_ir_rc"; then
  echo -e "${Red}- Consumer IR AIDL init 配置替换失败"
  exit 1
fi
if ! sudo python3 "$consumer_ir_dir"/update_vintf.py "$consumer_ir_manifest"; then
  echo -e "${Red}- Consumer IR VINTF 清单更新失败"
  exit 1
fi
# 从源码构建 marble/VNDK 32 Bluetooth Audio profile 并接入正式镜像。
echo -e "${Red}- 添加 Bluetooth Audio AIDL 适配"
bluetooth_audio_rom_dir="$GITHUB_WORKSPACE"/tools/bluetooth_audio_aidl_bridge/rom_integration
if ! sudo bash "$bluetooth_audio_rom_dir"/build_and_install.sh \
  "$ANDROID_NDK" \
  "$CARGO" \
  "$a7z" \
  "$GITHUB_WORKSPACE"/images \
  "$GITHUB_WORKSPACE"/images/system/system \
  "$GITHUB_WORKSPACE"/images/config \
  "$device"; then
  echo -e "${Red}- Bluetooth Audio AIDL 正式镜像接入失败"
  exit 1
fi
# 为 Android framework 提供 IVibrator/default 兼容代理
echo -e "${Red}- 添加震动 Binder 兼容代理"
# 固定底包仅提供 vibratorfeature，直接补入 default 代理。
vibrator_source_manifest=$(sudo grep -rlE --include='*.xml' -- \
  '<fqname>[[:space:]]*IVibrator/vibratorfeature[[:space:]]*</fqname>' \
  "$GITHUB_WORKSPACE"/images/vendor/etc/vintf \
  "$GITHUB_WORKSPACE"/images/odm/etc/vintf)
vibrator_alias_dir="$GITHUB_WORKSPACE"/tools/vibrator_alias
vibrator_alias_binary="$GITHUB_WORKSPACE"/images/vendor/bin/hw/vendor.vibrator-default-alias
if ! sudo "$vibrator_alias_dir"/build.sh "$ANDROID_NDK" "$vibrator_alias_binary"; then
  echo -e "${Red}- 震动 Binder 兼容代理编译失败"
  exit 1
fi

if ! sudo cp -f "$vibrator_alias_dir"/vendor.vibrator-default-alias.rc \
  "$GITHUB_WORKSPACE"/images/vendor/etc/init/; then
  echo -e "${Red}- 震动 Binder 兼容代理 init 配置复制失败"
  exit 1
fi
if ! sudo sed -Ei '/<fqname>[[:space:]]*IVibrator\/vibratorfeature[[:space:]]*<\/fqname>/a\        <fqname>IVibrator/default</fqname>' \
  "$vibrator_source_manifest"; then
  echo -e "${Red}- vibrator VINTF 清单修改失败"
  exit 1
fi

vibrator_vendor_sepolicy="$GITHUB_WORKSPACE"/images/vendor/etc/selinux/vendor_sepolicy.cil
if ! sudo python3 "$vibrator_alias_dir"/patch_vendor_sepolicy.py \
  "$vibrator_vendor_sepolicy" \
  "$vibrator_alias_dir"/vendor.vibrator-default-alias.cil \
  "$GITHUB_WORKSPACE"/images/vendor/etc/selinux \
  "$GITHUB_WORKSPACE"/images/odm/etc/selinux; then
  echo -e "${Red}- 震动兼容代理 SELinux 策略注入失败"
  exit 1
fi

append_vendor_metadata "/vendor/bin/hw/vendor\.vibrator-default-alias u:object_r:hal_vibrator_default_exec:s0" \
  "$GITHUB_WORKSPACE"/images/config/vendor_file_contexts || exit 1
append_vendor_metadata "vendor/bin/hw/vendor.vibrator-default-alias 0 2000 0755" \
  "$GITHUB_WORKSPACE"/images/config/vendor_fs_config || exit 1
append_vendor_metadata "/vendor/etc/init/vendor\.vibrator-default-alias\.rc u:object_r:vendor_configs_file:s0" \
  "$GITHUB_WORKSPACE"/images/config/vendor_file_contexts || exit 1
append_vendor_metadata "vendor/etc/init/vendor.vibrator-default-alias.rc 0 0 0644" \
  "$GITHUB_WORKSPACE"/images/config/vendor_fs_config || exit 1
# 恢复 vendor SDK 32 Dolby AC-4 decoder 的私有初始化
echo -e "${Red}- 添加 Dolby AC-4 OMX 兼容层"
ac4_compat_dir="$GITHUB_WORKSPACE"/tools/ac4_compat
ac4_vendor_root="$GITHUB_WORKSPACE"/images/vendor
ac4_runtime_sdk=$(grep -m1 '^ro.build.version.sdk=' "$system_build_prop" | cut -d'=' -f2-)
if [[ ! "$ac4_runtime_sdk" =~ ^[0-9]+$ ]]; then
  echo -e "${Red}- 无法识别移植系统的 Android API: $ac4_runtime_sdk"
  exit 1
fi
if ! sudo bash "$ac4_compat_dir"/build.sh \
  "$ANDROID_NDK" "$ac4_vendor_root" "$ac4_runtime_sdk" "$device"; then
  echo -e "${Red}- Dolby AC-4 OMX 兼容层构建失败"
  exit 1
fi
append_vendor_metadata \
  "/vendor/lib/libstagefright_soft_ac4src\.so u:object_r:vendor_file:s0" \
  "$GITHUB_WORKSPACE"/images/config/vendor_file_contexts || exit 1
append_vendor_metadata \
  "vendor/lib/libstagefright_soft_ac4src.so 0 0 0644" \
  "$GITHUB_WORKSPACE"/images/config/vendor_fs_config || exit 1
# 关闭 GPU 抢占: 桌面 VK 上下文的 GPU hang 都出在抢占用的低优先级 RB 上
echo -e "${Red}- 关闭 GPU 抢占"
post_boot="$GITHUB_WORKSPACE"/images/vendor/bin/init.qcom.post_boot.sh
if [[ ! -f "$post_boot" ]]; then
  echo -e "${Red}- 缺少 vendor/bin/init.qcom.post_boot.sh"
  exit 1
fi
if ! sudo grep -q 'kgsl-3d0/preemption' "$post_boot"; then
  sudo tee -a "$post_boot" >/dev/null <<'EOF' || exit 1

if [ -f /sys/class/kgsl/kgsl-3d0/preemption ]; then
  echo 0 > /sys/class/kgsl/kgsl-3d0/preemption
fi
EOF
fi
End_Time 功能修复
### 功能修复结束

### 生成 super.img
echo -e "${Red}- 开始打包super.img"
Start_Time
partitions=("mi_ext" "product" "system" "system_ext" "vendor" "odm" "vendor_dlkm")
  for partition in "${partitions[@]}"; do
    echo -e "${Red}- 正在生成: $partition"
    sudo python3 "$GITHUB_WORKSPACE"/tools/fspatch.py "$GITHUB_WORKSPACE"/images/$partition "$GITHUB_WORKSPACE"/images/config/"$partition"_fs_config
    sudo python3 "$GITHUB_WORKSPACE"/tools/contextpatch.py "$GITHUB_WORKSPACE"/images/$partition "$GITHUB_WORKSPACE"/images/config/"$partition"_file_contexts None
    Start_Time
    sudo $erofs_mkfs --quiet -zlz4hc,9 -T 1230768000 --mount-point /$partition --fs-config-file "$GITHUB_WORKSPACE"/images/config/"$partition"_fs_config --file-contexts "$GITHUB_WORKSPACE"/images/config/"$partition"_file_contexts "$GITHUB_WORKSPACE"/super/$partition.img "$GITHUB_WORKSPACE"/images/$partition
    End_Time 打包erofs
    eval "$partition"_size=$(du -sb "$GITHUB_WORKSPACE"/super/$partition.img | awk {'print $1'})
    sudo rm -rf "$GITHUB_WORKSPACE"/images/$partition
  done
  sudo rm -rf "$GITHUB_WORKSPACE"/images/config
  $lpmake --metadata-size 65536 --super-name super --block-size 4096 \
  --partition mi_ext_a:readonly:"$mi_ext_size":qti_dynamic_partitions_a \
  --image mi_ext_a="$GITHUB_WORKSPACE"/super/mi_ext.img \
  --partition mi_ext_b:readonly:0:qti_dynamic_partitions_b \
  --partition odm_a:readonly:"$odm_size":qti_dynamic_partitions_a \
  --image odm_a="$GITHUB_WORKSPACE"/super/odm.img \
  --partition odm_b:readonly:0:qti_dynamic_partitions_b \
  --partition product_a:readonly:"$product_size":qti_dynamic_partitions_a \
  --image product_a="$GITHUB_WORKSPACE"/super/product.img \
  --partition product_b:readonly:0:qti_dynamic_partitions_b \
  --partition system_a:readonly:"$system_size":qti_dynamic_partitions_a \
  --image system_a="$GITHUB_WORKSPACE"/super/system.img \
  --partition system_b:readonly:0:qti_dynamic_partitions_b \
  --partition system_ext_a:readonly:"$system_ext_size":qti_dynamic_partitions_a \
  --image system_ext_a="$GITHUB_WORKSPACE"/super/system_ext.img \
  --partition system_ext_b:readonly:0:qti_dynamic_partitions_b \
  --partition vendor_a:readonly:"$vendor_size":qti_dynamic_partitions_a \
  --image vendor_a="$GITHUB_WORKSPACE"/super/vendor.img \
  --partition vendor_b:readonly:0:qti_dynamic_partitions_b \
  --partition vendor_dlkm_a:readonly:"$vendor_dlkm_size":qti_dynamic_partitions_a \
  --image vendor_dlkm_a="$GITHUB_WORKSPACE"/super/vendor_dlkm.img \
  --partition vendor_dlkm_b:readonly:0:qti_dynamic_partitions_b \
  --device super:9663676416 \
  --metadata-slots 3 \
  --group qti_dynamic_partitions_a:9663676416 \
  --group qti_dynamic_partitions_b:9663676416 \
  --virtual-ab -F \
  --output "$GITHUB_WORKSPACE"/super/super.img
  End_Time 打包super
  for partition in "${partitions[@]}"; do
    rm -rf "$GITHUB_WORKSPACE"/super/$partition.img
  done
### 生成 super.img 结束

### 输出刷机包
echo -e "${Red}- 开始生成刷机包"
echo -e "${Red}- 开始压缩super"
Start_Time
sudo find "$GITHUB_WORKSPACE"/super/ -exec touch -t 200901010000.00 {} \;
zstd -3 -f "$GITHUB_WORKSPACE"/super/super.img -o "$GITHUB_WORKSPACE"/firmware/super.img.zst
rm -f "$GITHUB_WORKSPACE"/super/super.img
End_Time 压缩super
# 生成刷机包
echo -e "${Red}- 生成刷机包"
Start_Time
cd "$GITHUB_WORKSPACE"/firmware
zip -r -1 "$GITHUB_WORKSPACE"/zip/marble_HyperT-${port_os_version}-BaSO4.zip $(ls | grep -v '^super.img.zst$')
zip -0 -u "$GITHUB_WORKSPACE"/zip/marble_HyperT-${port_os_version}-BaSO4.zip super.img.zst
sudo rm -rf "$GITHUB_WORKSPACE"/images
End_Time 压缩卡刷包
# 定制 ROM 包名
echo -e "${Red}- 定制 ROM 包名"
md5=$(md5sum "$GITHUB_WORKSPACE"/zip/marble_HyperT-${port_os_version}-BaSO4.zip)
echo "MD5=${md5:0:32}" >>$GITHUB_ENV
zip_md5=${md5:0:10}
rom_name="marble_HyperT-${port_os_version}-BaSO4-${zip_md5}.zip"
sudo mv "$GITHUB_WORKSPACE"/zip/marble_HyperT-${port_os_version}-BaSO4.zip "$GITHUB_WORKSPACE"/zip/"${rom_name}"
echo "rom_name=$rom_name" >>$GITHUB_ENV
### 输出刷机包结束


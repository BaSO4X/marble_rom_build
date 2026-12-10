# Marble 6.6 常显与双击唤醒

适用已验证的 HyperT `OS4.0.8.0.XPCCNXM` 与 `6.6.144-4k-marble-r1` 配对。面板为 M16T `36_0d_0b`。ROM 构建继续使用原有的文件覆盖与打包流程。

## 随 ROM 打包的产物

- `prebuilt/images/dtbo.img` 在索引 2 补回第四档 30 Hz，并在 Sleep Out 前恢复该面板的两条原厂初始化命令。其余 8 项 DTBO 载荷、选板参数及物理尺寸一致。
- `prebuilt/modules/msm_drm.ko` 在该面板的 30 Hz 视频模式使用 HFP。在 LP2 中，光感在原生 20–245 DBV 范围内线性映射，热控可进一步降低上限。过渡每步最多 8 DBV，写后等待 34 ms。常显跨分钟重绘时保留已提交的亮度。上限低于低亮档时以较低 DBV 提交，指纹高亮期间留到常显路径恢复再应用。120 Hz 与亮屏沿用原路径。
- 此分支的 `goodix_ts.ko` 与 `xiaomi_touch.ko` 已与实测双击修复产物逐字节一致，现有 `modules.dep` 已声明依赖。ROM 启动时由 init 开启 Goodix 的 `KEY_WAKEUP` 兼容上报，预装应用将 `Settings.Secure.double_tap_to_wake` 同步到触控驱动，用户关掉设置后仍可关闭唤醒。
- 预装的 `MarbleAodAls-v4.apk` 使用标准唤醒型 `TYPE_LIGHT` 光感。小米 DozeService 仍负责常显状态和样式。ROM 打包固定 EROFS 时间戳，v4 使用单独的 APK 文件名，让 PackageManager 重新解析应用及权限。包名和签名证书沿用原版。脚本校验 product 策略、启动镜像与模块的配对，再向现有打包树接入预构建产物。其他底包沿用原模块、原 DTBO 和原产品文件。匹配底包的候选损坏或部分写入异常会终止构建。

| 产物 | SHA-256 |
| --- | --- |
| `dtbo.img` | `354e843d2f8b22c81d812df59271ebcb1a27bcd789518743e79e5c59a9068060` |
| `msm_drm.ko` | `6afcd92b67ce4af447907ffcb199f52b1e123221a5285a05943a1339a0e93fc1` |
| `MarbleAodAls-v4.apk` | `be8856b6f2f84e245a0f38b229df2c795c27ff2722c1fec61a3bdbf946651358` |

## 源码与验收

应用源码和独立回放位于 `source/app`。可使用 JDK 17、Android SDK Platform 35 与 Build Tools 36.0.0 运行 `python3 source/app/build-app.py <SDK路径>`。已验证 APK 配对 `aod-service-cert.der` 的公钥映射。换签时应同时重新生成映射和已验证策略基线。

显示与触控差异位于 `source/patches`。触控补丁用于审阅已经进入上游基线的两模块。显示模块的重建脚本、底座补丁、内核配置、工具链和 ABI 检查均随源码提供。 [显示模块重建](source/BUILD.zh.md)

离线核对了 DTBO 独立 AVB 签名、三个模块的 PKCS#7、显示模块 727 项导入 CRC，以及 product 安装和重复执行。前版在 HyperT 实机确认 30 Hz HFP 文字完整、无横带、实体电源键唤醒正常。亮度后端实测完成暗→亮→暗，预装 APK 实测提交过升档。双击模块在 AOD 开关两个场景均有实体唤醒记录，启动设置同步有独立实测。热控修订为新编模块，已完成离线分支验证。完整 ROM 重打包、热控实机降档及最终组合重启后的两轮实体双击待复测。

线性版显示模块与 v4 APK 已在 HyperT A 槽配对验证。实机在 30 Hz DozeSuspend 下从 20 升到 245 DBV 用 1.881 秒，回落用 1.885 秒。两方向各 29 步，每步最多 8 DBV，亮屏及 120 Hz 全屏常显通过自动复测。自定义常显在暗处、台灯下和回到暗处的目测确认亮度够用，升降平顺。这里的数值是驱动回读，光学亮度未用仪器测量。

# 背景音乐

- 文件：`shennong-bgm.wav`（32kHz / 16bit / 单声道 / 48 秒无缝循环）
- 曲目：《本草清韵》（原创合成配乐）
- 编配：D 宫五声音阶（D-E-F#-A-B），古筝式拨弦 + 箫式长音 + 暖色铺底 + 轻风声与混响
- 生成方式：项目内 numpy 原创合成，无外部采样与版权素材，可随项目自由使用
- 前端：`index.html` 中 `<audio id="bgmAudio" loop>`，开关按钮由 `app.js` 的 `initBgm()` 控制，偏好存于 localStorage `sn_bgm_on`

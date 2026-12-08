export const PRESET_SAMPLES = [
  { key: "ok", label: "标准合格件" },
  { key: "shifted_ok", label: "偏移/旋转件" },
  { key: "missing", label: "缺料/缺角件" },
  { key: "broken_edge", label: "断边/缺边件" },
  { key: "oversize", label: "尺寸超差件" },
  { key: "skew", label: "变形/圆度异常" }
];

export const TEMPLATE_SLOTS = [
  { label: "槽位 A · 钣金件", value: "A" },
  { label: "槽位 B · 轴类件", value: "B" },
  { label: "槽位 C · 型材件", value: "C" }
];

export const PIPELINE_STEPS = [
  { num: "01", title: "MIPI GC2093 图像采集", desc: "640×480 RGB565 实时采集，10 帧预热稳定自动曝光" },
  { num: "02", title: "自适应光照补偿 (F2-2)", desc: "全帧 2×2 mean_pooled 降采样 + 基于 ROI 中位数与暗部极值动态阈值" },
  { num: "03", title: "位姿配准 + 几何/KPU 双模引擎", desc: "质心平移与主轴旋转配准 · Canny · Blobs · 模板差分红框 · LSD 棱边 + K230 KPU .kmodel 复检" },
  { num: "04", title: "声光报警、投屏与无重号回传 (任务 5 · F2-3)", desc: "PWM0 蜂鸣器报警 + Timer 心跳 + LCD 仪表盘 + 串口实时回传本机存储" }
];

export const ACCEPTANCE_CHECKS = [
  { name: "规定 1 轮廓实时叠加", desc: "Canny + 自动曝光 + LCD 实时显示" },
  { name: "规定 2 轮廓量化判废", desc: "Blobs 面积/周长超公差判 OK/NG" },
  { name: "规定 3 缺料定位", desc: "模板比对 + 腐蚀去抖 + 红框标出缺陷" },
  { name: "规定 4 直线棱边完整性", desc: "LSD find_line_segments 缺边/断边判废" },
  { name: "规定 5 节拍显示 + 留证", desc: "Timer + 吞吐率显示 + 自动保存异常帧" },
  { name: "自由 F2-1 量化指标", desc: "面积 / 周长 / 圆度 / 长宽比联合判废" },
  { name: "自由 F2-2 光照补偿", desc: "强弱光自适应动态阈值稳定检测" },
  { name: "自由 F2-3 自动编号存档", desc: "无重递增流水号 + CSV 与图像可追溯" }
];

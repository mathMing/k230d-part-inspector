<template>
  <div class="arch-layout">
    <div class="arch-left">
      <n-card size="small" title="硬件与软件处理流水线" style="margin-bottom:12px">
        <div class="pipe-list">
          <div class="pipe-node" v-for="s in steps" :key="s.num">
            <span class="pipe-num mono">{{ s.num }}</span>
            <div>
              <strong>{{ s.title }}</strong>
              <p class="muted">{{ s.desc }}</p>
            </div>
          </div>
        </div>
      </n-card>

      <n-card size="small" title="案例 2 全任务验收矩阵">
        <div class="chk-list">
          <div class="chk-item" v-for="c in checks" :key="c.name">
            <n-tag size="tiny" type="success" style="margin-right:6px">已完成</n-tag>
            <strong>{{ c.name }}：</strong>
            <span class="muted">{{ c.desc }}</span>
          </div>
        </div>
      </n-card>
    </div>

    <n-card size="small" title="K230D BOX 板端运行源码">
      <template #header-extra>
        <n-space size="small" align="center">
          <span class="muted mono" style="font-size:11px">{{ boardPath }}</span>
          <n-button size="tiny" @click="copyCode">复制源码</n-button>
        </n-space>
      </template>
      <pre class="code-viewer mono">{{ boardCode }}</pre>
    </n-card>
  </div>
</template>

<script setup>
import { useMessage } from "naive-ui";

const props = defineProps({
  boardPath: { type: String, default: "case2_part_inspector.py" },
  boardCode: { type: String, default: "" }
});
const msg = useMessage();

const steps = [
  { num: "01", title: "MIPI GC2093 图像采集", desc: "640×480 RGB565 实时采集，10 帧预热稳定自动曝光" },
  { num: "02", title: "自适应光照补偿 (F2-2)", desc: "全帧 2×2 mean_pooled 降采样 + 基于 ROI 中位数与暗部极值动态阈值" },
  { num: "03", title: "几何特征 + KPU AI 双模引擎 (任务 1~4)", desc: "Canny 轮廓 · Blobs 面积/周长/圆度 · 模板差分红框 · LSD 棱边 + 可选 nncase KPU" },
  { num: "04", title: "声光报警、投屏与无重号回传 (任务 5 · F2-3)", desc: "PWM0 蜂鸣器报警 + Timer 心跳 + LCD 仪表盘 + 串口实时回传本机存储" }
];

const checks = [
  { name: "规定 1 轮廓实时叠加", desc: "Canny + 自动曝光 + LCD 实时显示" },
  { name: "规定 2 轮廓量化判废", desc: "Blobs 面积/周长超公差判 OK/NG" },
  { name: "规定 3 缺料定位", desc: "模板比对 + 腐蚀去抖 + 红框标出缺陷" },
  { name: "规定 4 直线棱边完整性", desc: "LSD find_line_segments 缺边/断边判废" },
  { name: "规定 5 节拍显示 + 留证", desc: "Timer + 吞吐率显示 + 自动保存异常帧" },
  { name: "自由 F2-1 量化指标", desc: "面积 / 周长 / 圆度 / 长宽比联合判废" },
  { name: "自由 F2-2 光照补偿", desc: "强弱光自适应动态阈值稳定检测" },
  { name: "自由 F2-3 自动编号存档", desc: "无重递增流水号 + CSV 与图像可追溯" }
];

function copyCode() {
  navigator.clipboard.writeText(props.boardCode).then(() => msg.success("已复制板端源码到剪贴板"));
}
</script>

<style scoped>
.arch-layout { display: grid; grid-template-columns: 1fr 1.15fr; gap: 12px; align-items: start; }
.pipe-list, .chk-list { display: flex; flex-direction: column; gap: 8px; }
.pipe-node { display: flex; gap: 10px; background: #232730; border: 1px solid #303542; border-radius: 4px; padding: 9px; }
.pipe-num { background: #14161a; border: 1px solid #414859; border-radius: 3px; padding: 2px 6px; font-weight: 700; height: fit-content; }
.pipe-node p { margin: 2px 0 0; }
.chk-item { background: #232730; border: 1px solid #303542; border-radius: 4px; padding: 7px 10px; font-size: 12px; }
.muted { font-size: 12px; color: #8b93a6; }
.code-viewer { background: #0d0f12; border: 1px solid #303542; border-radius: 4px; padding: 12px; max-height: 600px; overflow: auto; font-size: 12px; line-height: 1.5; color: #cbd5e1; margin: 0; }
@media (max-width: 1024px) {
  .arch-layout { grid-template-columns: 1fr; }
}
</style>

<template>
  <view class="container">
    <view class="header-card">
      <view class="title-row">
        <text class="app-title">Brother DCP-T520W 打印助手</text>
        <text class="status-pill" :class="connected ? 'pill-ok' : 'pill-idle'">
          {{ connected ? '已连接' : '未连接' }}
        </text>
      </view>
      <text class="subtitle">对接开源 cups-web（Bearer API Key 鉴权），支持局域网图片直打</text>
    </view>

    <view class="card">
      <text class="section-title">1. 连接打印服务</text>
      <view class="field">
        <text class="label">cups-web 局域网地址</text>
        <input
          v-model="baseUrl"
          class="input"
          placeholder="例如 http://192.168.1.100:1180"
          @blur="saveConfig"
        />
      </view>
      <view class="field">
        <text class="label">API Key（Bearer 密钥）</text>
        <input
          v-model="apiKey"
          class="input"
          password
          placeholder="填写 cups-web 后台生成的 cw_... 密钥"
          @blur="saveConfig"
        />
      </view>
      <button class="btn-secondary" :loading="connecting" @click="handleConnect">
        {{ connecting ? '正在探测打印机...' : '连接并获取打印机列表' }}
      </button>

      <view v-if="printers.length > 0" class="field picker-field">
        <text class="label">选择目标打印机</text>
        <picker :range="printerLabels" :value="selectedPrinterIndex" @change="onPrinterChange">
          <view class="picker-box">
            <text>{{ printerLabels[selectedPrinterIndex] }}</text>
            <text class="picker-arrow">切换</text>
          </view>
        </picker>
      </view>
      <view v-else class="field">
        <text class="label">手动指定打印机队列 URI（可选）</text>
        <input
          v-model="manualPrinter"
          class="input"
          placeholder="例如 ipp://localhost:631/printers/Brother_DCP_T520W"
          @blur="saveConfig"
        />
      </view>
    </view>

    <view class="card">
      <text class="section-title">2. 选择待打印图片</text>
      <view v-if="imagePath" class="preview-wrap">
        <image :src="imagePath" mode="aspectFit" class="preview-img" />
        <view class="file-meta">
          <text class="meta-text">{{ imageInfoText }}</text>
          <text class="clear-btn" @click="clearImage">清除重选</text>
        </view>
      </view>
      <button class="btn-secondary" @click="handleChooseImage">
        {{ imagePath ? '重新选择图片' : '从相册 / 拍照选择图片' }}
      </button>
    </view>

    <view class="card">
      <text class="section-title">3. 打印参数</text>
      <view class="option-row">
        <text class="label">打印份数</text>
        <view class="stepper">
          <button class="step-btn" size="mini" @click="changeCopies(-1)">-</button>
          <text class="step-val">{{ copies }}</text>
          <button class="step-btn" size="mini" @click="changeCopies(1)">+</button>
        </view>
      </view>
      <view class="option-row">
        <text class="label">色彩模式</text>
        <view class="mode-group">
          <text
            class="mode-chip"
            :class="colorMode === 'color' ? 'chip-active' : ''"
            @click="colorMode = 'color'"
          >彩色</text>
          <text
            class="mode-chip"
            :class="colorMode === 'monochrome' ? 'chip-active' : ''"
            @click="colorMode = 'monochrome'"
          >黑白</text>
        </view>
      </view>
      <view class="field">
        <text class="label">打印预置名 preset_name（选填）</text>
        <input
          v-model="presetName"
          class="input"
          placeholder="留空则按上方份数与色彩参数打印"
        />
      </view>
    </view>

    <button class="btn-primary" :loading="printing" :disabled="printing" @click="handlePrint">
      {{ printing ? '正在发送打印任务...' : '立即打印图片' }}
    </button>

    <view v-if="statusMessage" class="notice-box" :class="statusError ? 'notice-err' : 'notice-ok'">
      <text>{{ statusMessage }}</text>
    </view>

    <view v-if="jobHistory.length > 0" class="card history-card">
      <text class="section-title">最近任务记录</text>
      <view v-for="item in jobHistory" :key="item.time" class="history-row">
        <text class="history-main">{{ item.printer }} · {{ item.copies }}份 ({{ item.modeLabel }})</text>
        <text class="history-sub">{{ item.time }} · {{ item.result }}</text>
      </view>
    </view>
  </view>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { fetchPrinters, submitImagePrint } from '../../utils/cupsWebClient'

const STORAGE_KEY = 'brother_t520w_cups_cfg_v1'

const baseUrl = ref('http://192.168.1.100:1180')
const apiKey = ref('')
const manualPrinter = ref('ipp://localhost:631/printers/Brother_DCP_T520W')
const printers = ref([])
const selectedPrinterIndex = ref(0)
const connected = ref(false)
const connecting = ref(false)
const lastConnectedUrl = ref('')
const lastConnectedKey = ref('')
let connectSeq = 0

const imagePath = ref('')
const imageSize = ref(null)
const copies = ref(1)
const colorMode = ref('color')
const presetName = ref('')

const printing = ref(false)
const statusMessage = ref('')
const statusError = ref(false)
const jobHistory = ref([])

const printerLabels = computed(() =>
  printers.value.map((p) => `${p.name}（${p.online ? '在线' : '离线'}）`)
)

const activePrinter = computed(() => {
  if (printers.value.length > 0) {
    const p = printers.value[selectedPrinterIndex.value]
    return p ? p.uri || '' : ''
  }
  return manualPrinter.value.trim()
})

const imageInfoText = computed(() => {
  if (!imagePath.value) return ''
  const kb = typeof imageSize.value === 'number' ? `${(imageSize.value / 1024).toFixed(1)} KB` : '已就绪'
  return `已选图片（${kb}）`
})

onMounted(() => {
  try {
    const saved = uni.getStorageSync(STORAGE_KEY)
    if (saved && typeof saved === 'object') {
      if (saved.baseUrl) baseUrl.value = saved.baseUrl
      if (saved.apiKey) apiKey.value = saved.apiKey
      if (saved.manualPrinter) manualPrinter.value = saved.manualPrinter
    }
  } catch {
    // ignore storage read error
  }
})

function saveConfig() {
  try {
    uni.setStorageSync(STORAGE_KEY, {
      baseUrl: baseUrl.value.trim(),
      apiKey: apiKey.value.trim(),
      manualPrinter: manualPrinter.value.trim()
    })
  } catch {
    // ignore storage write error
  }
}

function setNotice(msg, isErr = false) {
  statusMessage.value = msg
  statusError.value = isErr
}

function resetConnectionState() {
  connected.value = false
  printers.value = []
  selectedPrinterIndex.value = 0
  lastConnectedUrl.value = ''
  lastConnectedKey.value = ''
}

watch([baseUrl, apiKey], () => {
  if (
    connected.value ||
    printers.value.length > 0 ||
    baseUrl.value.trim() !== lastConnectedUrl.value ||
    apiKey.value.trim() !== lastConnectedKey.value
  ) {
    resetConnectionState()
  }
})

async function handleConnect() {
  saveConfig()
  const reqSeq = ++connectSeq
  const reqUrl = baseUrl.value.trim()
  const reqKey = apiKey.value.trim()
  connecting.value = true
  setNotice('', false)
  try {
    const res = await fetchPrinters(reqUrl, reqKey)
    if (reqSeq !== connectSeq || baseUrl.value.trim() !== reqUrl || apiKey.value.trim() !== reqKey) {
      return
    }
    printers.value = res.printers
    selectedPrinterIndex.value = 0
    connected.value = true
    lastConnectedUrl.value = reqUrl
    lastConnectedKey.value = reqKey
    if (res.printers.length === 0) {
      setNotice('已连上 cups-web，但未检测到已添加打印机，请先在后台添加 Brother DCP-T520W', true)
    } else {
      setNotice(`连接成功，发现 ${res.printers.length} 台打印机`, false)
    }
  } catch (err) {
    if (reqSeq !== connectSeq) return
    resetConnectionState()
    setNotice(err?.message || '连接失败', true)
  } finally {
    if (reqSeq === connectSeq) {
      connecting.value = false
    }
  }
}

function onPrinterChange(e) {
  selectedPrinterIndex.value = Number(e?.detail?.value || 0)
}

function handleChooseImage() {
  uni.chooseImage({
    count: 1,
    sizeType: ['original', 'compressed'],
    sourceType: ['album', 'camera'],
    success(res) {
      const path = res.tempFilePaths?.[0] || ''
      const rawSize = res.tempFiles?.[0]?.size
      const size = typeof rawSize === 'number' ? rawSize : null
      imagePath.value = path
      imageSize.value = size
      setNotice('', false)
    },
    fail(err) {
      if (!String(err?.errMsg || '').includes('cancel')) {
        setNotice('选择图片失败，请检查相册权限', true)
      }
    }
  })
}

function clearImage() {
  imagePath.value = ''
  imageSize.value = null
}

function changeCopies(delta) {
  const next = copies.value + delta
  if (next >= 1 && next <= 99) {
    copies.value = next
  }
}

async function handlePrint() {
  saveConfig()
  const currentUrl = baseUrl.value.trim()
  const currentKey = apiKey.value.trim()
  if (
    printers.value.length > 0 &&
    (!connected.value || currentUrl !== lastConnectedUrl.value || currentKey !== lastConnectedKey.value)
  ) {
    resetConnectionState()
    setNotice('服务地址或 API Key 已变更，请先重新连接获取最新打印机队列', true)
    return
  }
  printing.value = true
  setNotice('', false)
  const snapshot = {
    baseUrl: currentUrl,
    apiKey: currentKey,
    printer: activePrinter.value,
    filePath: imagePath.value,
    fileSize: imageSize.value,
    copies: copies.value,
    colorMode: colorMode.value,
    presetName: presetName.value
  }
  try {
    const res = await submitImagePrint(snapshot)
    const jobId = res.jobId
    setNotice(`打印任务提交成功（任务号：${jobId}）`, false)
    const now = new Date()
    const hh = String(now.getHours()).padStart(2, '0')
    const mm = String(now.getMinutes()).padStart(2, '0')
    const ss = String(now.getSeconds()).padStart(2, '0')
    jobHistory.value.unshift({
      time: `${hh}:${mm}:${ss}`,
      printer: snapshot.printer,
      copies: snapshot.copies,
      modeLabel: snapshot.colorMode === 'monochrome' ? '黑白' : '彩色',
      result: `成功 (${jobId})`
    })
    if (jobHistory.value.length > 10) {
      jobHistory.value.pop()
    }
  } catch (err) {
    setNotice(err?.message || '打印提交失败', true)
  } finally {
    printing.value = false
  }
}
</script>

<style scoped>
.container {
  padding: 24rpx;
  padding-bottom: 60rpx;
}
.header-card {
  background: linear-gradient(135deg, #1e40af, #2563eb);
  color: #ffffff;
  border-radius: 20rpx;
  padding: 28rpx;
  margin-bottom: 24rpx;
}
.title-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.app-title {
  font-size: 34rpx;
  font-weight: 700;
}
.status-pill {
  font-size: 22rpx;
  padding: 6rpx 16rpx;
  border-radius: 999rpx;
}
.pill-ok {
  background: #10b981;
  color: #ffffff;
}
.pill-idle {
  background: rgba(255, 255, 255, 0.22);
  color: #ffffff;
}
.subtitle {
  display: block;
  margin-top: 12rpx;
  font-size: 24rpx;
  opacity: 0.9;
}
.card {
  background: #ffffff;
  border-radius: 20rpx;
  padding: 24rpx;
  margin-bottom: 24rpx;
  box-shadow: 0 4rpx 16rpx rgba(15, 23, 42, 0.05);
}
.section-title {
  display: block;
  font-size: 30rpx;
  font-weight: 700;
  color: #111827;
  margin-bottom: 18rpx;
}
.field {
  margin-bottom: 18rpx;
}
.label {
  display: block;
  font-size: 26rpx;
  color: #4b5563;
  margin-bottom: 8rpx;
}
.input {
  background: #f9fafb;
  border: 2rpx solid #e5e7eb;
  border-radius: 12rpx;
  padding: 16rpx 20rpx;
  font-size: 26rpx;
}
.picker-field {
  margin-top: 18rpx;
}
.picker-box {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: #eff6ff;
  border: 2rpx solid #bfdbfe;
  border-radius: 12rpx;
  padding: 18rpx 20rpx;
  font-size: 26rpx;
  color: #1e3a8a;
}
.picker-arrow {
  color: #2563eb;
  font-weight: 600;
}
.preview-wrap {
  margin-bottom: 18rpx;
}
.preview-img {
  width: 100%;
  height: 360rpx;
  background: #f3f4f6;
  border-radius: 12rpx;
}
.file-meta {
  display: flex;
  justify-content: space-between;
  margin-top: 10rpx;
  font-size: 24rpx;
}
.meta-text {
  color: #4b5563;
}
.clear-btn {
  color: #dc2626;
}
.option-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20rpx;
}
.stepper {
  display: flex;
  align-items: center;
  gap: 16rpx;
}
.step-btn {
  margin: 0;
  padding: 0 22rpx;
}
.step-val {
  font-size: 30rpx;
  font-weight: 700;
  min-width: 48rpx;
  text-align: center;
}
.mode-group {
  display: flex;
  gap: 16rpx;
}
.mode-chip {
  padding: 10rpx 28rpx;
  border-radius: 999rpx;
  font-size: 26rpx;
  background: #f3f4f6;
  color: #374151;
}
.chip-active {
  background: #2563eb;
  color: #ffffff;
  font-weight: 600;
}
.btn-secondary {
  background: #eff6ff;
  color: #1d4ed8;
  border-radius: 14rpx;
  font-size: 28rpx;
  font-weight: 600;
}
.btn-primary {
  background: #1d4ed8;
  color: #ffffff;
  border-radius: 16rpx;
  font-size: 30rpx;
  font-weight: 700;
  padding: 6rpx 0;
}
.notice-box {
  margin-top: 20rpx;
  padding: 20rpx 24rpx;
  border-radius: 14rpx;
  font-size: 26rpx;
}
.notice-ok {
  background: #ecfdf5;
  color: #065f46;
  border: 2rpx solid #a7f3d0;
}
.notice-err {
  background: #fef2f2;
  color: #991b1b;
  border: 2rpx solid #fecaca;
}
.history-card {
  margin-top: 24rpx;
}
.history-row {
  padding: 14rpx 0;
  border-bottom: 2rpx solid #f3f4f6;
}
.history-main {
  display: block;
  font-size: 26rpx;
  color: #111827;
}
.history-sub {
  display: block;
  margin-top: 4rpx;
  font-size: 22rpx;
  color: #6b7280;
}
</style>

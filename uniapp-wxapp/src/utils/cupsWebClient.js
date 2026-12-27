const ALLOWED_IMAGE_EXTS = new Set(['jpg', 'jpeg', 'png', 'webp', 'bmp'])
const MAX_IMAGE_BYTES = 20 * 1024 * 1024
const BASE_URL_RE = /^(https?):\/\/([^\s/?#:]+|\[[0-9a-fA-F:]+\])(?::(\d{1,5}))?(\/[^\s?#]*)?$/i
const PRINTER_URI_RE = /^(ipps?|https?):\/\/([^\s/?#:]+|\[[0-9a-fA-F:]+\])(?::(\d{1,5}))?(\/[^\s?#]*)?$/i
const JOB_URI_ID_RE = /^(?:ipps?|https?):\/\/[^\s/?#]+\/jobs\/([1-9]\d*)$/i
const CTRL_CHAR_RE = /[\u0000-\u001F\u007F]/

function isValidPort(portStr) {
  if (!portStr) return true
  const n = Number(portStr)
  return Number.isInteger(n) && n >= 1 && n <= 65535
}

export function isValidPrinterUri(raw) {
  const s = String(raw || '').trim()
  if (!s || /\s/.test(s) || CTRL_CHAR_RE.test(s)) return false
  const m = PRINTER_URI_RE.exec(s)
  return Boolean(m && isValidPort(m[3]))
}

export function extractValidJobId(rawJobId) {
  if (typeof rawJobId === 'number' && Number.isInteger(rawJobId) && rawJobId > 0) {
    return String(rawJobId)
  }
  if (typeof rawJobId === 'string') {
    const s = rawJobId.trim()
    if (/^[1-9]\d*$/.test(s)) return s
    const m = JOB_URI_ID_RE.exec(s)
    if (m) return m[1]
  }
  return ''
}

export function normalizeBaseUrl(rawUrl) {
  const raw = String(rawUrl || '').trim()
  if (!raw) {
    throw new Error('请先填写 cups-web 服务地址，例如 http://192.168.1.100:1180')
  }
  if (/\s/.test(raw) || CTRL_CHAR_RE.test(raw) || raw.includes('?') || raw.includes('#')) {
    throw new Error('服务地址格式非法：不能包含空格、控制字符、查询参数（?）或锚点（#）')
  }
  const trimmed = raw.replace(/\/+$/, '')
  const m = BASE_URL_RE.exec(trimmed)
  if (!m || !isValidPort(m[3])) {
    throw new Error('服务地址格式非法：需为合法 http:// 或 https:// 地址及有效端口（1-65535）')
  }
  return trimmed
}

export function buildAuthHeaders(apiKey) {
  const token = String(apiKey || '').trim()
  if (!token) {
    throw new Error('请填写 cups-web API Key（在后台设置生成，以 cw_ 开头）')
  }
  return {
    Authorization: `Bearer ${token}`
  }
}

export function parsePrintersResponse(payload) {
  let data = payload
  if (typeof data === 'string') {
    try {
      data = JSON.parse(data)
    } catch {
      throw new Error('打印服务返回的不是合法 JSON（请检查地址、端口或反代登录页）')
    }
  }
  if (!data || typeof data !== 'object') {
    throw new Error('打印服务返回格式异常（缺少打印机列表）')
  }
  if (!Array.isArray(data) && (data.ok === false || data.error)) {
    throw new Error(`获取打印机列表失败：${data.error || data.message || '服务端返回错误'}`)
  }
  const list = Array.isArray(data)
    ? data
    : Array.isArray(data?.printers)
      ? data.printers
      : Array.isArray(data?.data)
        ? data.data
        : null

  if (!Array.isArray(list)) {
    throw new Error('打印服务返回不符合打印机列表契约')
  }

  return list.map((item) => {
    if (typeof item === 'string') {
      const trimmed = item.trim()
      if (!isValidPrinterUri(trimmed)) {
        throw new Error('打印机列表包含非法记录（非有效队列 URI）')
      }
      return { id: trimmed, name: trimmed, uri: trimmed, state: 'idle', online: true }
    }
    if (!item || typeof item !== 'object' || Array.isArray(item) || item.error) {
      throw new Error('打印机列表包含非法或错误记录')
    }
    const name = String(item.name || item.printer || item.display_name || item.uri || '').trim()
    const rawUri = String(item.uri || item.printer_uri || '').trim()
    const uri = isValidPrinterUri(rawUri) ? rawUri : ''
    if (!name || !uri) {
      throw new Error('打印机列表包含缺少名称或有效 URI 的异常记录')
    }
    const rawState = String(item.state || item.status || 'idle').toLowerCase()
    const offline = rawState.includes('stop') || rawState.includes('offline') || rawState.includes('error')
    return {
      id: uri,
      name,
      uri,
      state: rawState,
      online: !offline
    }
  })
}

export function validatePrintRequest({
  baseUrl,
  apiKey,
  printer,
  filePath,
  fileName,
  fileSize,
  copies
}) {
  const cleanUrl = normalizeBaseUrl(baseUrl)
  const headers = buildAuthHeaders(apiKey)
  const cleanPrinter = String(printer || '').trim()
  if (!cleanPrinter) {
    throw new Error('请先连接并选择目标打印机队列 URI（如 ipp://localhost:631/printers/Brother_DCP_T520W）')
  }
  if (!isValidPrinterUri(cleanPrinter)) {
    throw new Error('打印机参数必须是合法队列 URI（禁止裸名称、空格、查询串或非法端口）')
  }
  if (!filePath) {
    throw new Error('请先选择需要打印的图片')
  }
  if (typeof fileSize === 'number') {
    if (fileSize <= 0) {
      throw new Error('所选图片文件为空（0 字节），无法打印')
    }
    if (fileSize > MAX_IMAGE_BYTES) {
      throw new Error('图片超过 20MB 限制，请压缩后重试')
    }
  }
  const targetName = String(fileName || filePath || '').toLowerCase()
  const dotIdx = targetName.lastIndexOf('.')
  if (dotIdx !== -1) {
    const ext = targetName.slice(dotIdx + 1).split('?')[0]
    if (ext && !ALLOWED_IMAGE_EXTS.has(ext)) {
      throw new Error(`不支持的文件格式 .${ext}，仅支持 JPG/PNG/WEBP/BMP 图片`)
    }
  }
  const copiesNum = Number(copies)
  if (!Number.isInteger(copiesNum) || copiesNum < 1 || copiesNum > 99) {
    throw new Error('打印份数必须是 1 到 99 之间的整数')
  }
  return { cleanUrl, headers, cleanPrinter, copiesNum }
}

export function fetchPrinters(baseUrl, apiKey) {
  const cleanUrl = normalizeBaseUrl(baseUrl)
  const headers = buildAuthHeaders(apiKey)
  return new Promise((resolve, reject) => {
    uni.request({
      url: `${cleanUrl}/api/printers`,
      method: 'GET',
      header: headers,
      timeout: 8000,
      success(res) {
        if (res.statusCode === 401 || res.statusCode === 403) {
          reject(new Error('API Key 鉴权失败（401/403），请检查 cups-web 密钥'))
          return
        }
        if (res.statusCode < 200 || res.statusCode >= 300) {
          reject(new Error(`连接失败（HTTP ${res.statusCode}）`))
          return
        }
        try {
          const printers = parsePrintersResponse(res.data)
          resolve({ statusCode: res.statusCode, printers, raw: res.data })
        } catch (parseErr) {
          reject(parseErr)
        }
      },
      fail(err) {
        reject(new Error(`无法连接打印服务：${err?.errMsg || '网络不可达，请确认与打印机在同一局域网'}`))
      }
    })
  })
}

export function submitImagePrint({
  baseUrl,
  apiKey,
  printer,
  filePath,
  fileName,
  fileSize,
  copies = 1,
  colorMode = 'color',
  presetName = ''
}) {
  const { cleanUrl, headers, cleanPrinter, copiesNum } = validatePrintRequest({
    baseUrl,
    apiKey,
    printer,
    filePath,
    fileName,
    fileSize,
    copies
  })

  const formData = {
    printer: cleanPrinter,
    copies: String(copiesNum),
    color: colorMode === 'color' ? 'true' : 'false'
  }
  if (String(presetName || '').trim()) {
    formData.preset_name = String(presetName).trim()
  }

  return new Promise((resolve, reject) => {
    uni.uploadFile({
      url: `${cleanUrl}/api/print`,
      filePath,
      name: 'file',
      header: headers,
      formData,
      timeout: 30000,
      success(res) {
        let parsed = res.data
        if (typeof parsed === 'string') {
          try {
            parsed = JSON.parse(parsed)
          } catch {
            parsed = { message: parsed }
          }
        }
        if (res.statusCode === 401 || res.statusCode === 403) {
          reject(new Error('API Key 鉴权失败（401/403）'))
          return
        }
        if (res.statusCode < 200 || res.statusCode >= 300) {
          const detail = parsed?.error || parsed?.message || `HTTP ${res.statusCode}`
          reject(new Error(`打印提交失败：${detail}`))
          return
        }
        if (!parsed || typeof parsed !== 'object' || parsed.ok === false || parsed.error) {
          const detail = parsed?.error || parsed?.message || '服务端返回异常状态'
          reject(new Error(`打印未成功：${detail}`))
          return
        }
        const rawJobId = parsed.jobId ?? parsed.job_id ?? null
        const validJobId = extractValidJobId(rawJobId)
        if (!validJobId) {
          if (parsed.ok === true && typeof rawJobId === 'string' && rawJobId.trim().toLowerCase() === 'ok') {
            reject(new Error('打印状态待确认：服务端返回 ok 但未提供任务号，请检查打印机队列避免重复打印'))
            return
          }
          const detail = parsed?.message || '服务端未返回有效任务号（正整数或 /jobs/<正整数> URI）'
          reject(new Error(`打印响应异常：${detail}`))
          return
        }
        resolve({
          statusCode: res.statusCode,
          jobId: validJobId,
          rawJobId: String(rawJobId).trim(),
          data: parsed
        })
      },
      fail(err) {
        reject(new Error(`上传打印失败：${err?.errMsg || '网络异常'}`))
      }
    })
  })
}

const ALLOWED_IMAGE_EXTS = new Set(['jpg', 'jpeg', 'png', 'webp', 'bmp'])
const MAX_IMAGE_BYTES = 20 * 1024 * 1024
const VALID_PRINTER_URI_RE = /^(?:ipps?|https?):\/\/[^/\s]+/i

export function normalizeBaseUrl(rawUrl) {
  const trimmed = String(rawUrl || '').trim().replace(/\/+$/, '')
  if (!trimmed) {
    throw new Error('请先填写 cups-web 服务地址，例如 http://192.168.1.100:1180')
  }
  if (!/^https?:\/\/[^/\s]+/i.test(trimmed)) {
    throw new Error('服务地址必须以 http:// 或 https:// 开头')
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

  return list
    .map((item) => {
      if (typeof item === 'string') {
        const validUri = VALID_PRINTER_URI_RE.test(item) ? item : ''
        return { id: validUri || item, name: item, uri: validUri, state: 'idle', online: true }
      }
      const name = item?.name || item?.printer || item?.display_name || item?.uri || ''
      const rawUri = String(item?.uri || item?.printer_uri || '').trim()
      const uri = VALID_PRINTER_URI_RE.test(rawUri) ? rawUri : ''
      const rawState = String(item?.state || item?.status || 'idle').toLowerCase()
      const offline = rawState.includes('stop') || rawState.includes('offline') || rawState.includes('error')
      return {
        id: uri || name,
        name: name || uri,
        uri,
        state: rawState,
        online: !offline
      }
    })
    .filter((p) => Boolean(p.id))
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
  if (!VALID_PRINTER_URI_RE.test(cleanPrinter)) {
    throw new Error('打印机参数必须是有效队列 URI（以 ipp://、ipps://、http:// 或 https:// 开头），不能使用裸名称')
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
        const isValidPosInt =
          (typeof rawJobId === 'number' && Number.isInteger(rawJobId) && rawJobId > 0) ||
          (typeof rawJobId === 'string' && /^[1-9]\d*$/.test(rawJobId.trim()))
        if (rawJobId !== null && rawJobId !== undefined && !isValidPosInt) {
          reject(new Error('打印响应异常：任务号 jobId 不是有效正整数'))
          return
        }
        const validJobId = isValidPosInt ? String(rawJobId).trim() : ''
        if (parsed.ok !== true && !validJobId) {
          const detail = parsed?.message || '服务端未返回有效成功确认（缺少 ok=true 或有效正整数 jobId）'
          reject(new Error(`打印响应异常：${detail}`))
          return
        }
        resolve({
          statusCode: res.statusCode,
          jobId: validJobId,
          data: parsed
        })
      },
      fail(err) {
        reject(new Error(`上传打印失败：${err?.errMsg || '网络异常'}`))
      }
    })
  })
}

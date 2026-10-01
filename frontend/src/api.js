import axios from 'axios'

/**
 * 기본: `/api` → Vite dev/preview 프록시 → 백엔드
 * 프록시 없이 열 때만: frontend/.env.local 에
 *   VITE_API_BASE_URL=http://127.0.0.1:8001
 */
const apiBase =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, '') || '/api'

const api = axios.create({ baseURL: apiBase })

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

export default api

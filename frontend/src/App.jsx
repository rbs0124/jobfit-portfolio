import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext'
import Layout from './components/Layout'
import RouteErrorBoundary from './components/RouteErrorBoundary'
import Login from './pages/Login'
import Register from './pages/Register'
import Match from './pages/Match'
import Mentor from './pages/Mentor'
import Company from './pages/Company'
import MyPage from './pages/MyPage'

function RequireAuth({ children }) {
  const { ready, isAuthenticated } = useAuth()

  if (!ready) {
    return (
      <div className="flex h-screen min-h-0 items-center justify-center bg-zinc-950 px-4 text-sm text-zinc-400 antialiased">
        세션 확인 중…
      </div>
    )
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />
  }

  return children
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route
            path="/*"
            element={
              <RequireAuth>
                <Layout>
                  <Routes>
                    <Route path="/match" element={<Match />} />
                    <Route
                      path="/mentor"
                      element={
                        <RouteErrorBoundary>
                          <Mentor />
                        </RouteErrorBoundary>
                      }
                    />
                    <Route path="/company" element={<Company />} />
                    <Route path="/me" element={<MyPage />} />
                    <Route path="*" element={<Navigate to="/match" replace />} />
                  </Routes>
                </Layout>
              </RequireAuth>
            }
          />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  )
}

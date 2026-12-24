import { Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './context/AuthContext'
import { ToastProvider } from './components/Toast'
import { WorkspaceProvider } from './context/WorkspaceContext'
import { RequireAuth, RequireRole } from './components/RouteGuards'
import { AppLayout } from './layout/AppLayout'
import { LoginPage } from './pages/LoginPage'
import { DashboardPage } from './pages/DashboardPage'
import { ChatPage } from './pages/ChatPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { ProfilePage } from './pages/ProfilePage'
import { SettingsPage } from './pages/SettingsPage'
import { AdminPage } from './pages/AdminPage'
import { PermissionsPage } from './pages/PermissionsPage'
import { AlertsPage } from './pages/AlertsPage'
import { AuditLogsPage } from './pages/AuditLogsPage'
import { ConnectivityPage } from './pages/ConnectivityPage'
import { AgentPage } from './pages/AgentPage'

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          element={
            <RequireAuth>
              {/* Workspace + folder watching live above the pages, so the
                  connected folder keeps syncing whatever page is open. */}
              <WorkspaceProvider>
                <AppLayout />
              </WorkspaceProvider>
            </RequireAuth>
          }
        >
          <Route path="/" element={<DashboardPage />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/agent" element={<AgentPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route
            path="/admin"
            element={
              <RequireRole role="DIRECTOR">
                <AdminPage />
              </RequireRole>
            }
          />
          <Route
            path="/connectivity"
            element={<ConnectivityPage />}
          />
          <Route
            path="/permissions"
            element={
              <RequireRole role="DIRECTOR">
                <PermissionsPage />
              </RequireRole>
            }
          />
          <Route
            path="/alerts"
            element={
              <RequireRole role="DIRECTOR">
                <AlertsPage />
              </RequireRole>
            }
          />
          <Route
            path="/audit"
            element={
              <RequireRole role="DIRECTOR">
                <AuditLogsPage />
              </RequireRole>
            }
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </ToastProvider>
    </AuthProvider>
  )
}

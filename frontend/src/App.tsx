import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/layout/Layout'
import { ScrollToTop } from './components/layout/ScrollToTop'
import { DetectPage } from './pages/DetectPage'
import { EvaluationsPage } from './pages/EvaluationsPage'
import { HistoryPage } from './pages/HistoryPage'
import { MetaQAPage } from './pages/MetaQAPage'
import { SettingsPage } from './pages/SettingsPage'
import { WebAnalysisPage } from './pages/WebAnalysisPage'
import { ThemeProvider } from './theme/ThemeProvider'

export default function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <ScrollToTop />
        <Layout>
          <Routes>
            <Route path="/" element={<DetectPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/evaluations" element={<EvaluationsPage />} />
            <Route path="/metaqa" element={<MetaQAPage />} />
            <Route path="/web-analysis" element={<WebAnalysisPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </ThemeProvider>
  )
}

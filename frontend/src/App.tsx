import { Route, Routes } from 'react-router-dom'
import TopBar from './components/TopBar'
import CreatePage from './pages/CreatePage'
import RenderPage from './pages/RenderPage'
import LibraryPage from './pages/LibraryPage'
import HealthPage from './pages/HealthPage'

export default function App() {
  return (
    <div className="app">
      <div className="shell">
        <TopBar />
        <Routes>
          <Route path="/" element={<CreatePage />} />
          <Route path="/render/:id" element={<RenderPage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/health" element={<HealthPage />} />
          <Route path="*" element={<CreatePage />} />
        </Routes>
      </div>
    </div>
  )
}

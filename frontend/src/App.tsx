import { NavLink, Route, Routes } from "react-router-dom";

import { DashboardPage } from "./pages/DashboardPage";
import { DealPage } from "./pages/DealPage";
import { ItemPage } from "./pages/ItemPage";
import { ReviewPage } from "./pages/ReviewPage";
import { RunPage, RunsPage } from "./pages/RunsPage";

export function App() {
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">
          CRM <span>· duplicate detection</span>
        </span>
        <nav>
          <NavLink to="/" end>
            Dashboard
          </NavLink>
          <NavLink to="/runs">Run history</NavLink>
          <a href="/docs" target="_blank" rel="noreferrer">
            API docs
          </a>
        </nav>
      </header>
      <div className="content">
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:runId" element={<RunPage />} />
          <Route path="/runs/:runId/items/:itemId" element={<ItemPage />} />
          <Route path="/workspaces/:workspaceId/deals/:dealId" element={<DealPage />} />
          <Route path="/workspaces/:workspaceId/reviews/:caseId" element={<ReviewPage />} />
          <Route path="*" element={<p className="state">Page not found.</p>} />
        </Routes>
      </div>
    </div>
  );
}

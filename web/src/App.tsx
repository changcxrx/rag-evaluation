import { lazy } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";

import { AppLayout } from "./layout/AppLayout";
import { ToastProvider } from "./ui/Toast";

const DashboardPage = lazy(() => import("./pages/DashboardPage").then(module => ({ default: module.DashboardPage })));
const ModelsPage = lazy(() => import("./pages/ModelsPage").then(module => ({ default: module.ModelsPage })));
const DatasetsPage = lazy(() => import("./pages/DatasetsPage").then(module => ({ default: module.DatasetsPage })));
const DatasetDetailPage = lazy(() => import("./pages/DatasetDetailPage").then(module => ({ default: module.DatasetDetailPage })));
const AdapterDetailPage = lazy(() => import("./pages/AdaptersPage").then(module => ({ default: module.AdapterDetailPage })));
const AdaptersPage = lazy(() => import("./pages/AdaptersPage").then(module => ({ default: module.AdaptersPage })));
const TargetsPage = lazy(() => import("./pages/TargetsPage").then(module => ({ default: module.TargetsPage })));
const TargetDetailPage = lazy(() => import("./pages/TargetDetailPage").then(module => ({ default: module.TargetDetailPage })));
const RunsPage = lazy(() => import("./pages/RunsPage").then(module => ({ default: module.RunsPage })));
const RunNewPage = lazy(() => import("./pages/RunNewPage").then(module => ({ default: module.RunNewPage })));
const RunDetailPage = lazy(() => import("./pages/RunDetailPage").then(module => ({ default: module.RunDetailPage })));
const RunReportPage = lazy(() => import("./pages/RunReportPage").then(module => ({ default: module.RunReportPage })));
const ComparisonsPage = lazy(() => import("./pages/ComparisonsPage").then(module => ({ default: module.ComparisonsPage })));
const ComparisonDetailPage = lazy(() => import("./pages/ComparisonDetailPage").then(module => ({ default: module.ComparisonDetailPage })));

function NotFound() {
  return (
    <div className="flex flex-col items-center justify-center py-24 text-center">
      <p className="mono text-xs text-muted">404</p>
      <h2 className="mt-2 text-lg font-semibold">页面不存在</h2>
      <Link to="/" className="btn btn-primary mt-4">返回工作台</Link>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <Routes>
          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route element={<AppLayout />}>
            <Route index element={<DashboardPage />} />
            <Route path="models" element={<ModelsPage />} />
            <Route path="datasets" element={<DatasetsPage />} />
            <Route path="datasets/:datasetId" element={<DatasetDetailPage />} />
            <Route path="adapters" element={<AdaptersPage />} />
            <Route path="adapters/:adapterName" element={<AdapterDetailPage />} />
            <Route path="targets" element={<TargetsPage />} />
            <Route path="targets/:targetId" element={<TargetDetailPage />} />
            <Route path="runs" element={<RunsPage />} />
            <Route path="runs/new" element={<RunNewPage />} />
            <Route path="runs/:runId" element={<RunDetailPage />} />
            <Route path="runs/:runId/report" element={<RunReportPage />} />
            <Route path="reports" element={<Navigate to="/runs" replace />} />
            <Route path="comparisons" element={<ComparisonsPage />} />
            <Route path="comparisons/:comparisonId" element={<ComparisonDetailPage />} />
            <Route path="users" element={<Navigate to="/" replace />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </ToastProvider>
    </BrowserRouter>
  );
}

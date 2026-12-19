import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppLayout } from "@/components/layout/AppLayout";
import { RosterProvider } from "@/hooks/useRosterContext";

const OverviewPage = lazy(() => import("@/pages/OverviewPage").then(module => ({ default: module.OverviewPage })));
const RosterPlannerPage = lazy(() => import("@/pages/RosterPlannerPage").then(module => ({ default: module.RosterPlannerPage })));
const CoverageAnalysisPage = lazy(() => import("@/pages/CoverageAnalysisPage").then(module => ({ default: module.CoverageAnalysisPage })));
const ConflictResolutionPage = lazy(() => import("@/pages/ConflictResolutionPage").then(module => ({ default: module.ConflictResolutionPage })));
const EmployeesPage = lazy(() => import("@/pages/EmployeesPage").then(module => ({ default: module.EmployeesPage })));
const BrandsProcessesPage = lazy(() => import("@/pages/BrandsProcessesPage").then(module => ({ default: module.BrandsProcessesPage })));
const PodsAssignmentsPage = lazy(() => import("@/pages/PodsAssignmentsPage").then(module => ({ default: module.PodsAssignmentsPage })));
const LeaveHolidayPage = lazy(() => import("@/pages/LeaveHolidayPage").then(module => ({ default: module.LeaveHolidayPage })));
const RosterHistoryPage = lazy(() => import("@/pages/RosterHistoryPage").then(module => ({ default: module.RosterHistoryPage })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RosterProvider>
        <BrowserRouter>
          <AppLayout>
            <Suspense fallback={<p role="status" className="p-6">Loading page...</p>}>
              <Routes>
                <Route path="/" element={<OverviewPage />} />
                <Route path="/planner" element={<RosterPlannerPage />} />
                <Route path="/coverage" element={<CoverageAnalysisPage />} />
                <Route path="/conflicts" element={<ConflictResolutionPage />} />
                <Route path="/employees" element={<EmployeesPage />} />
                <Route path="/brands" element={<BrandsProcessesPage />} />
                <Route path="/pods" element={<PodsAssignmentsPage />} />
                <Route path="/leaves" element={<LeaveHolidayPage />} />
                <Route path="/history" element={<RosterHistoryPage />} />
              </Routes>
            </Suspense>
          </AppLayout>
        </BrowserRouter>
      </RosterProvider>
    </QueryClientProvider>
  );
}

export default App;

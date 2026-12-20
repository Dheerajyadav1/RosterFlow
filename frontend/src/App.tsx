import { Component, lazy, Suspense, type ErrorInfo, type ReactNode } from "react";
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

class ErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean; message: string }> {
  state = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message || "Unexpected rendering error" };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("UI ErrorBoundary caught:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div role="alert" className="mx-auto my-12 max-w-md rounded-lg border border-rose-200 bg-rose-50 p-6 text-center text-sm text-rose-900">
          <h2 className="text-base font-semibold">Something went wrong</h2>
          <p className="mt-1.5 text-xs text-rose-700">{this.state.message}</p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="mt-4 rounded-md bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-700"
          >
            Reload page
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RosterProvider>
        <BrowserRouter>
          <AppLayout>
            <ErrorBoundary>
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
            </ErrorBoundary>
          </AppLayout>
        </BrowserRouter>
      </RosterProvider>
    </QueryClientProvider>
  );
}

export default App;

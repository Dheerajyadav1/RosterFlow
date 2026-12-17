import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppLayout } from "@/components/layout/AppLayout";
import { RosterProvider } from "@/hooks/useRosterContext";
import { OverviewPage } from "@/pages/OverviewPage";
import { RosterPlannerPage } from "@/pages/RosterPlannerPage";
import { CoverageAnalysisPage } from "@/pages/CoverageAnalysisPage";
import { ConflictResolutionPage } from "@/pages/ConflictResolutionPage";
import { EmployeesPage } from "@/pages/EmployeesPage";
import { BrandsProcessesPage } from "@/pages/BrandsProcessesPage";
import { PodsAssignmentsPage } from "@/pages/PodsAssignmentsPage";
import { LeaveHolidayPage } from "@/pages/LeaveHolidayPage";
import { RosterHistoryPage } from "@/pages/RosterHistoryPage";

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
          </AppLayout>
        </BrowserRouter>
      </RosterProvider>
    </QueryClientProvider>
  );
}

export default App;

import React, { createContext, useContext, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/services/api";
import type {
  Brand,
  BrandProcessConfig,
  Employee,
  EmployeeAbsence,
  EmployeeAllocation,
  Pod,
  ProcessItem,
  PublicHoliday,
  RosterDetail,
  RosterSummary,
} from "@/types/roster";

interface RosterContextValue {
  month: string;
  setMonth: (m: string) => void;
  selectedRosterId: number | null;
  setSelectedRosterId: (id: number | null) => void;
  rosters: RosterSummary[];
  activeRoster: RosterDetail | undefined;
  isLoadingRoster: boolean;
  rosterLoadFailed: boolean;
  pods: Pod[];
  employees: Employee[];
  brands: Brand[];
  processes: ProcessItem[];
  configs: BrandProcessConfig[];
  allocations: EmployeeAllocation[];
  holidays: PublicHoliday[];
  absences: EmployeeAbsence[];
  refreshAll: () => Promise<void>;
}

const RosterContext = createContext<RosterContextValue | null>(null);

export const RosterProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const queryClient = useQueryClient();
  const [month, setMonth] = useState<string>("2027-01");
  const [selectedRosterId, setSelectedRosterId] = useState<number | null>(null);

  const rostersQuery = useQuery({
    queryKey: ["rosters", month],
    queryFn: () => api.listRosters(month),
  });

  const rosters = useMemo(() => rostersQuery.data ?? [], [rostersQuery.data]);

  useEffect(() => {
    if (rosters.length === 0) {
      setSelectedRosterId(null);
      return;
    }
    const stillExists = rosters.some((r) => r.id === selectedRosterId);
    if (!stillExists) {
      const preferred = rosters.find((r) => r.status !== "ARCHIVED") ?? rosters[0];
      setSelectedRosterId(preferred.id);
    }
  }, [rosters, selectedRosterId]);

  const activeRosterQuery = useQuery({
    queryKey: ["roster-detail", selectedRosterId],
    queryFn: () => api.getRoster(selectedRosterId!),
    enabled: selectedRosterId !== null,
  });

  const podsQuery = useQuery({ queryKey: ["pods"], queryFn: api.listPods });
  const employeesQuery = useQuery({ queryKey: ["employees"], queryFn: api.listEmployees });
  const brandsQuery = useQuery({ queryKey: ["brands"], queryFn: api.listBrands });
  const processesQuery = useQuery({ queryKey: ["processes"], queryFn: api.listProcesses });
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: api.listConfigs });
  const allocationsQuery = useQuery({ queryKey: ["allocations"], queryFn: api.listAllocations });
  const holidaysQuery = useQuery({ queryKey: ["holidays"], queryFn: api.listHolidays });
  const absencesQuery = useQuery({ queryKey: ["absences"], queryFn: api.listAbsences });

  const refreshAll = async () => {
    await queryClient.invalidateQueries();
  };

  return (
    <RosterContext.Provider
      value={{
        month,
        setMonth,
        selectedRosterId,
        setSelectedRosterId,
        rosters,
        activeRoster: activeRosterQuery.data?.month === month ? activeRosterQuery.data : undefined,
        rosterLoadFailed: activeRosterQuery.isError || rostersQuery.isError,
        isLoadingRoster: activeRosterQuery.isLoading || rostersQuery.isLoading,
        pods: podsQuery.data ?? [],
        employees: employeesQuery.data ?? [],
        brands: brandsQuery.data ?? [],
        processes: processesQuery.data ?? [],
        configs: configsQuery.data ?? [],
        allocations: allocationsQuery.data ?? [],
        holidays: holidaysQuery.data ?? [],
        absences: absencesQuery.data ?? [],
        refreshAll,
      }}
    >
      {children}
    </RosterContext.Provider>
  );
};

// eslint-disable-next-line react-refresh/only-export-components
export function useRosterContext(): RosterContextValue {
  const ctx = useContext(RosterContext);
  if (!ctx) throw new Error("useRosterContext must be used inside RosterProvider");
  return ctx;
}

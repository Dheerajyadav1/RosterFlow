# RosterFlow in three minutes

## First 30 seconds - Review the baseline

Open the [live application](https://roster-flow-rouge.vercel.app/) or [local demo](http://localhost:3000). The hosted API can take a minute to wake up. Select January 2027 in a fresh sandbox. The seeded example has 34 employees, four pods and 20 brands. Sixteen brands have one primary owner.

Check for 1,467 filled staffing slots across 1,403 required process-days and zero blocking errors. A process that requires multiple people contributes multiple slots to one process-day.

## Next 45 seconds - Inspect the five views

In **Roster Planner**, switch between Company-Wide, Pod-Wise, Brand-Wise, Process-Wise and Employee-Wise. Compare GlowAura Skincare with UrbanPulse Fashion. In **Coverage Analysis**, inspect UrbanPulse Customer Support on January 15 and 16. The flash sale raises the minimum from two people to three each day.

## Next 60 seconds - Preview a change

1. In **Roster Planner**, open **What-If Simulator** and choose **Employee Planned Leave**.
2. Choose Ananya Sharma (EMP-002) for January 14 through 15 and run the simulation.
3. Compare the original, unrepaired and repaired staffing percentages. In the validated demo, leave reduced coverage to 99.59% and created six blocking conflicts. A suggested repair returned coverage to 100%. The particular shifts can vary.
4. Inspect the affected brands and shift changes. Close the preview without applying it to keep the saved roster unchanged.

## Last 45 seconds - Explain validation and history

Open **Roster History**. Check the revision status and the objective reached at each solver stage. A feasible schedule can have full coverage even when the solver cannot prove that the preference score is optimal. Validation determines whether publication is allowed.

For an unresolved case, use **Conflict Resolution** in a separate sandbox with a coverage gap. Inspect eligibility, capacity and rest constraints before choosing a backup. If none qualify, the manager must change staffing or availability before publishing.

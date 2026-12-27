import { api } from "./api";
import type { Dataset, Run, Target } from "./types";

export async function resourceNames(runs: Run[]) {
  const datasets = [...new Set(runs.map((run) => run.dataset_id))];
  const targets = [...new Set(runs.map((run) => run.target_id))];
  const [ds, ts] = await Promise.all([
    Promise.all(datasets.map(async (id) => [id, await api<Dataset>(`/v1/datasets/${id}`).then((x) => x.name).catch(() => "名称不可用")] as const)),
    Promise.all(targets.map(async (id) => [id, await api<Target>(`/v1/targets/${id}`).then((x) => x.name).catch(() => "名称不可用")] as const)),
  ]);
  return { datasetNames: new Map(ds), targetNames: new Map(ts) };
}

// Hivemind admin panel: the Tags page. The tag directory over every memory (GET admin/tags), with
// a fleet choice; each tag links to the memory browser filtered by it (ADR 0174).

import { api, guarded, loadAgentsAndFleets, state, pageHead, refreshButton, card, fill } from "./core.js";
import { tagDirectory } from "./tagdir.js";

export async function viewTags(root) {
  await loadAgentsAndFleets();
  const directory = tagDirectory({
    fetchRows: (fleet, limit) => guarded(() => api("GET", "admin/tags", { query: { fleet_id: fleet, limit } })),
    view: "memories",
    rowFilters: (tag, fleet) => ({ tags: tag, state: "active", fleet }),
    fleets: state.fleets,
  });
  fill(root,
    pageHead("Tags", "What the hive covers: the topic tags of the active memories, most used first. Look for one topic under several spellings. Status tags such as open-question are not listed.", refreshButton()),
    card(null, directory.el));
  await directory.load();
}

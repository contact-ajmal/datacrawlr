// ----------------------------------------------------------------------------
// Data access layer
//
// All UI code should import data helpers from this module rather than directly
// from `@/lib/mock-data`. Today this is a transparent re-export of the mock
// helpers; once `@/lib/api-client` exists, swap the export source based on
// `NEXT_PUBLIC_USE_MOCK_DATA`. Function names + signatures stay identical so
// component code never has to change.
//
// Note: the mock helpers are sync; the future api-client will return promises.
// Callers that need to be future-proof should already `await` these — most do
// (server components await) or treat them as values that may eventually change.
// ----------------------------------------------------------------------------

export {
  collections,
  curators,
  datasets,
  edges,
  getCollectionBySlug,
  getCollections,
  getCollectionsByCurator,
  getDatasetBySlug,
  getGraph,
  getRecentlyUpdated,
  getRelatedDatasets,
  getTrendingDatasets,
  searchDatasets,
} from "@/lib/mock-data"

import {visualFamilyManifests} from "./visualRegistry";

export const createRemotionRegistryContract = () => ({
  version: 1,
  families: Object.fromEntries(
    visualFamilyManifests.map((manifest) => [
      manifest.family,
      {
        patterns: Object.fromEntries(
          Object.entries(manifest.contracts).map(([pattern, contract]) => [
            pattern,
            contract,
          ]),
        ),
      },
    ]),
  ),
});


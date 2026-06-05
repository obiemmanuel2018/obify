import {documentaryEventManifest} from "../kits/documentary/events";
import {newsEventManifest} from "../kits/news/events";
import {storytellingEventManifest} from "../kits/storytelling/events";
import type {PresentationEvent, TemplateFamily} from "../schema";
import type {EventComponent} from "./types";

export type EventManifest = {
  family: TemplateFamily;
  components: Partial<Record<PresentationEvent["component"], EventComponent>>;
};

const eventManifests = [
  documentaryEventManifest,
  newsEventManifest,
  storytellingEventManifest,
] satisfies EventManifest[];

export const resolveEventComponent = ({
  family,
  component,
}: {
  family: TemplateFamily;
  component: PresentationEvent["component"];
}): EventComponent | null => {
  const manifest = eventManifests.find((candidate) => candidate.family === family);
  return manifest?.components[component] ?? null;
};

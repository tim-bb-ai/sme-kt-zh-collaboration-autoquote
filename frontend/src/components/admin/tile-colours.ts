// bb's CI colours for the icon tiles of the admin, taken in turn so that neighbours never have the same one (Tim, 15.12.2026).
const TILE_COLOURS = ["bg-bb-blau", "bg-bb-gruen", "bg-bb-gelb", "bg-bb-lachs", "bg-bb-rot", "bg-bb-grau-hell"] as const;

export const tileColour = (index: number): string => TILE_COLOURS[index % TILE_COLOURS.length];

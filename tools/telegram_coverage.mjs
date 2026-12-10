import { readFileSync } from "node:fs";
import { coverageSelections } from "../frontend/src/alertCoverage.js";

const input = JSON.parse(readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(coverageSelections(input)));

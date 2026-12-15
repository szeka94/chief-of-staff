// A stand-in for Herdr's "fs/promises" (its `exists` is Herdr's own): the demo's Save writes nothing here.
export const writeFile = async () => {};
export const exists = async () => false;

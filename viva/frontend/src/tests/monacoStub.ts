export const Range = class {
  constructor(
    public startLineNumber: number,
    public startColumn: number,
    public endLineNumber: number,
    public endColumn: number
  ) {}
};
export const KeyMod = { CtrlCmd: 2048 };
export const KeyCode = { KeyS: 49 };
export default { Range, KeyMod, KeyCode };

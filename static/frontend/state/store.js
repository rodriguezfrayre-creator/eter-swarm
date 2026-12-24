import {reducer} from './reducer.js';
export const clone = value => structuredClone(value);
function freeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.values(value).forEach(freeze); Object.freeze(value);
  }
  return value;
}
export function createStore(initialState) {
  let state = freeze(clone(initialState));
  const subscriptions = new Set();
  return {
    getState: () => state,
    dispatch(action) {
      const next = reducer(state, action);
      if (next === state) return;
      state = freeze(next);
      for (const sub of [...subscriptions]) {
        const value = sub.selector(state);
        if (!Object.is(value, sub.value)) { const previous = sub.value; sub.value = value; sub.listener(value, previous); }
      }
    },
    subscribe(selector, listener) {
      const sub = {selector, listener, value: selector(state)};
      subscriptions.add(sub); return () => subscriptions.delete(sub);
    }
  };
}

/** Reducer is transport/DOM independent. Updates always replace state, never mutate callers. */
export function reducer(state, action) {
  if (action.type === 'state/replace') return action.state;
  return state;
}

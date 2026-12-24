import {createFixtures,createMockAdapter} from './data/mock.js';
import {createStore} from './state/store.js';
import {createActions} from './state/actions.js';
export * as selectors from './state/selectors.js';
export {createPreferences} from './data/preferences.js';
export {normalizeTaskStatus} from './data/adapters.js';
export {createFixtures,createStore,createActions,createMockAdapter};
/** No DOM ownership or automatic boot. The integration layer owns exactly one instance. */
export function createFrontend(options={}) {
  const initial=options.initialState||createFixtures();
  if(options.preferences) initial.ui.preferences=options.preferences.load();
  const store=createStore(initial);
  const adapter=options.adapter||createMockAdapter(options.clock);
  const actions=createActions(store,adapter,options);
  return {store,actions,destroy:()=>actions.dispose()};
}

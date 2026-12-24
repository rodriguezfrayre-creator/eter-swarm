/** Explicit storage injection: only presentation preferences cross this boundary. */
export function createPreferences(storage, key='eter.frontend.preferences.v1') {
  const sanitize=value=>({
    theme:['system','light','dark'].includes(value?.theme)?value.theme:'system',
    reducedMotion:value?.reducedMotion===true,
    defaultView:['squad','chat','missions'].includes(value?.defaultView)?value.defaultView:'squad'
  });
  return {
    load(){try{return sanitize(JSON.parse(storage.getItem(key)||'{}'));}catch{return sanitize({});}},
    save(value){storage.setItem(key,JSON.stringify(sanitize(value)));}
  };
}

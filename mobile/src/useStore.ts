import {useEffect, useState} from 'react';

type Store<S> = {state: S; subscribe(fn: (s: S) => void): () => void};

export function useStore<S>(store: Store<S>): S {
  const [s, setS] = useState(store.state);
  useEffect(() => store.subscribe(setS), [store]);
  return s;
}

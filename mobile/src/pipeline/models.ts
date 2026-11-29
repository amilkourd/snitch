// Where the model files are. A file in the app's Documents/models/ folder wins over the copy in
// the app bundle (iOS) or APK assets (Android), so a new tagger version is a file copy:
//   iOS sim:  xcrun simctl get_app_container booted <bundle id> data -> Documents/models/
//   device:   xcrun devicectl device copy to --domain-type appDataContainer ...
//   Android:  adb push tagger.gguf /sdcard/Android/data/<package>/files/models/ (see README)

import {Platform} from 'react-native';
import * as FS from '@dr.pogodin/react-native-fs';

export type ModelPath = {path: string; source: 'documents' | 'bundle' | 'missing'};

function overrideDirs(): string[] {
  const dirs = [`${FS.DocumentDirectoryPath}/models`];
  if (Platform.OS === 'android' && FS.ExternalDirectoryPath) {
    dirs.push(`${FS.ExternalDirectoryPath}/models`); // adb-pushable without root
  }
  return dirs;
}

export async function resolveModel(name: string): Promise<ModelPath> {
  for (const dir of overrideDirs()) {
    const p = `${dir}/${name}`;
    if (await FS.exists(p)) {
      return {path: p, source: 'documents'};
    }
  }
  if (Platform.OS === 'ios') {
    const p = `${FS.MainBundlePath}/models/${name}`;
    return {path: p, source: (await FS.exists(p)) ? 'bundle' : 'missing'};
  }
  // Android: models packed as uncompressed APK assets are copied out once (native code needs a path).
  const dest = `${FS.DocumentDirectoryPath}/models/${name}`;
  try {
    if (await FS.existsAssets(`models/${name}`)) {
      await FS.mkdir(`${FS.DocumentDirectoryPath}/models`);
      await FS.copyFileAssets(`models/${name}`, dest);
      return {path: dest, source: 'bundle'};
    }
  } catch {
    // fall through
  }
  return {path: dest, source: 'missing'};
}

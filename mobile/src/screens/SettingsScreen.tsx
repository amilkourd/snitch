// Server URL and PHONE_TOKEN, entered once and kept in the keychain.

import React, {useEffect, useState} from 'react';
import {Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, View} from 'react-native';
import {engine} from '../engine';
import {relay} from '../relay/RelayClient';
import {loadSettings, phoneUrl, saveSettings} from '../settings';
import {useStore} from '../useStore';

export function SettingsScreen() {
  const r = useStore(relay);
  const e = useStore(engine);
  const [url, setUrl] = useState('');
  const [token, setToken] = useState('');
  const [saved, setSaved] = useState('');

  useEffect(() => {
    loadSettings().then(s => {
      setUrl(s.url);
      setToken(s.token);
    });
  }, []);

  async function save() {
    await saveSettings({url: url.trim(), token: token.trim()});
    setSaved('Saved to the keychain');
    relay.start(phoneUrl(url), token);
  }

  const on = r.conn !== 'off';

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
      <Text style={styles.h}>Settings</Text>
      <Text style={styles.label}>Snitch server (PUBLIC_URL, or the laptop's address)</Text>
      <TextInput
        style={styles.input}
        value={url}
        onChangeText={setUrl}
        placeholder="wss://xxxx.trycloudflare.com or 192.168.1.20:8000"
        placeholderTextColor="#5f6f80"
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="url"
      />
      <Text style={styles.hint}>Connects to {phoneUrl(url) || '...'}</Text>
      <Text style={styles.label}>PHONE_TOKEN (from the server's .env)</Text>
      <TextInput
        style={styles.input}
        value={token}
        onChangeText={setToken}
        placeholder="token"
        placeholderTextColor="#5f6f80"
        autoCapitalize="none"
        autoCorrect={false}
        secureTextEntry
        textContentType="oneTimeCode"
        autoComplete="off"
        importantForAutofill="no"
      />
      <Pressable style={styles.btn} onPress={save}>
        <Text style={styles.btnText}>Save and connect</Text>
      </Pressable>
      {saved ? <Text style={styles.hint}>{saved}</Text> : null}

      <View style={styles.row}>
        <Text style={styles.label}>Relay on</Text>
        <Switch value={on} onValueChange={v => (v ? relay.start(phoneUrl(url), token) : relay.stop())} />
      </View>
      <Text style={styles.status}>
        {r.conn}
        {r.connDetail ? ` · ${r.connDetail}` : ''}
      </Text>
      {r.error ? <Text style={styles.err}>{r.error}</Text> : null}

      <Text style={[styles.h, styles.mt]}>Models</Text>
      <Text style={styles.status}>whisper: {e.stt.state} {e.stt.detail}</Text>
      <Text style={styles.status}>tagger: {e.tagger.state} {e.tagger.detail}</Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: {flex: 1, backgroundColor: '#0f141a'},
  content: {padding: 16},
  h: {color: '#fff', fontSize: 22, fontWeight: '700', marginBottom: 10},
  mt: {marginTop: 24},
  label: {color: '#c8d4df', fontSize: 14, marginTop: 10, marginBottom: 6},
  input: {backgroundColor: '#18212b', color: '#fff', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 10, fontSize: 15},
  hint: {color: '#7f8fa0', fontSize: 12, marginTop: 4},
  btn: {backgroundColor: '#2f7de1', borderRadius: 10, paddingVertical: 12, alignItems: 'center', marginTop: 16},
  btnText: {color: '#fff', fontSize: 16, fontWeight: '700'},
  row: {flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 16},
  status: {color: '#9fb0c0', fontSize: 13, marginTop: 4},
  err: {color: '#ff6b6b', fontSize: 13, marginTop: 4},
});

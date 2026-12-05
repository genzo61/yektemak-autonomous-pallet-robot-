// Gizli degerler: yerelde expo-secure-store (Keychain/Keystore). expo-secure-store web'i desteklemez;
// web derlemesinde (gelistirme/demo) AsyncStorage'a (localStorage) duser.
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

const web = Platform.OS === "web";

export const secret = {
  get: (k: string): Promise<string | null> => (web ? AsyncStorage.getItem(k) : SecureStore.getItemAsync(k)),
  set: (k: string, v: string): Promise<void> => (web ? AsyncStorage.setItem(k, v) : SecureStore.setItemAsync(k, v)),
  remove: (k: string): Promise<void> => (web ? AsyncStorage.removeItem(k) : SecureStore.deleteItemAsync(k)),
};

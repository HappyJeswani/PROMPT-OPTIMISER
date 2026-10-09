import { getApp, getApps, initializeApp } from "@firebase/app";
import { getAuth } from "@firebase/auth";

export function getFirebaseAuth() {
  const requiredSettings = {
    apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
    authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
    projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
    appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID,
  };
  const missing = Object.entries(requiredSettings)
    .filter(([, value]) => !value)
    .map(([name]) => name);
  if (missing.length) {
    throw new Error(
      `Firebase sign-in is not configured. Missing: ${missing.join(", ")}`,
    );
  }

  const app =
    getApps().length > 0
      ? getApp()
      : initializeApp({
          apiKey: requiredSettings.apiKey,
          authDomain: requiredSettings.authDomain,
          projectId: requiredSettings.projectId,
          appId: requiredSettings.appId,
        });
  return getAuth(app);
}

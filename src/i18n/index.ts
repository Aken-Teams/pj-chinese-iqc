import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import LanguageDetector from 'i18next-browser-languagedetector'
import { siteLevelsPostProcessor } from './siteLevels'

import zhCNCommon from './locales/zh-CN/common.json'
import zhCNLogin from './locales/zh-CN/login.json'
import zhCNDashboard from './locales/zh-CN/dashboard.json'
import zhCNUpload from './locales/zh-CN/upload.json'
import zhCNReview from './locales/zh-CN/review.json'
import zhCNCompare from './locales/zh-CN/compare.json'
import zhCNHistory from './locales/zh-CN/history.json'
import zhCNAnalysis from './locales/zh-CN/analysis.json'
import zhCNSpecLookup from './locales/zh-CN/specLookup.json'
import zhCNAnalytics from './locales/zh-CN/analytics.json'
import zhCNSettings from './locales/zh-CN/settings.json'
import zhCNManual from './locales/zh-CN/manual.json'
import zhCNAdmin from './locales/zh-CN/admin.json'
import zhCNAudit from './locales/zh-CN/audit.json'

import zhTWCommon from './locales/zh-TW/common.json'
import zhTWLogin from './locales/zh-TW/login.json'
import zhTWDashboard from './locales/zh-TW/dashboard.json'
import zhTWUpload from './locales/zh-TW/upload.json'
import zhTWReview from './locales/zh-TW/review.json'
import zhTWCompare from './locales/zh-TW/compare.json'
import zhTWHistory from './locales/zh-TW/history.json'
import zhTWAnalysis from './locales/zh-TW/analysis.json'
import zhTWSpecLookup from './locales/zh-TW/specLookup.json'
import zhTWAnalytics from './locales/zh-TW/analytics.json'
import zhTWSettings from './locales/zh-TW/settings.json'
import zhTWManual from './locales/zh-TW/manual.json'
import zhTWAdmin from './locales/zh-TW/admin.json'
import zhTWAudit from './locales/zh-TW/audit.json'

import enCommon from './locales/en/common.json'
import enLogin from './locales/en/login.json'
import enDashboard from './locales/en/dashboard.json'
import enUpload from './locales/en/upload.json'
import enReview from './locales/en/review.json'
import enCompare from './locales/en/compare.json'
import enHistory from './locales/en/history.json'
import enAnalysis from './locales/en/analysis.json'
import enSpecLookup from './locales/en/specLookup.json'
import enAnalytics from './locales/en/analytics.json'
import enSettings from './locales/en/settings.json'
import enManual from './locales/en/manual.json'
import enAdmin from './locales/en/admin.json'
import enAudit from './locales/en/audit.json'

i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .use(siteLevelsPostProcessor)
  .init({
    // 岡山 calls the grades 內規 / QC, not TMTT / 特規 — see siteLevels.ts.
    postProcess: ['siteLevels'],
    resources: {
      'zh-CN': {
        common: zhCNCommon, login: zhCNLogin, dashboard: zhCNDashboard,
        upload: zhCNUpload, review: zhCNReview, compare: zhCNCompare,
        history: zhCNHistory, analysis: zhCNAnalysis, specLookup: zhCNSpecLookup, analytics: zhCNAnalytics, settings: zhCNSettings,
        manual: zhCNManual, admin: zhCNAdmin, audit: zhCNAudit,
      },
      'zh-TW': {
        common: zhTWCommon, login: zhTWLogin, dashboard: zhTWDashboard,
        upload: zhTWUpload, review: zhTWReview, compare: zhTWCompare,
        history: zhTWHistory, analysis: zhTWAnalysis, specLookup: zhTWSpecLookup, analytics: zhTWAnalytics, settings: zhTWSettings,
        manual: zhTWManual, admin: zhTWAdmin, audit: zhTWAudit,
      },
      en: {
        common: enCommon, login: enLogin, dashboard: enDashboard,
        upload: enUpload, review: enReview, compare: enCompare,
        history: enHistory, analysis: enAnalysis, specLookup: enSpecLookup, analytics: enAnalytics, settings: enSettings,
        manual: enManual, admin: enAdmin, audit: enAudit,
      },
    },
    fallbackLng: 'zh-CN',
    defaultNS: 'common',
    interpolation: { escapeValue: false },
    detection: {
      order: ['localStorage', 'querystring'],
      caches: ['localStorage'],
    },
  })

export default i18n

import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import '@fontsource/ibm-plex-sans-kr/400.css';
import '@fontsource/ibm-plex-sans-kr/500.css';
import '@fontsource/ibm-plex-sans-kr/700.css';
import '@fontsource/ibm-plex-mono/400.css';
import '@fontsource/ibm-plex-mono/500.css';
import '../styles.css';

export const metadata: Metadata = {
  title: '차량 신호 지속 테스트 데모',
  description: '가상 차량이 생성한 CAN 프레임을 VSS 신호로 변환해 Zenoh로 전송하고, 수신 측에서 4가지 검사로 판정하는 지속 테스트 데모',
};

const RootLayout = ({ children }: { children: ReactNode }) => (
  <html lang="ko">
    <body>{children}</body>
  </html>
);

export default RootLayout;

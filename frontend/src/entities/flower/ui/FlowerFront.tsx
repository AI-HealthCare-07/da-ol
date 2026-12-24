import { flowerFront } from "../model";

export default function FlowerFront({ code, className }: { code: string | null; className: string }) {
  const flower = flowerFront(code);
  if (flower) return <img src={`/flowers/front/${flower.image}.png`} alt="" className={className} />;

  // 종류를 알 수 없어도 개화한 날은 빈 흙과 구별한다.
  return (
    <svg aria-hidden="true" viewBox="0 0 32 32" className={className}>
      <path d="M16 32V16M16 28Q6 28 5 20Q14 20 16 28M16 25Q18 17 27 17Q25 25 16 25" fill="#8da646" stroke="#8da646" strokeWidth="2" />
      <path d="M16 2 26 11 16 20 6 11Z" fill="#f4c24d" stroke="#f4c24d" strokeLinejoin="round" strokeWidth="4" />
      <circle cx="16" cy="11" r="4" fill="#fff7dc" />
    </svg>
  );
}

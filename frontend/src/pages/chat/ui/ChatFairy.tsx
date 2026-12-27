// F-1 인사와 답변 말풍선 왼쪽의 장식 (REQ-CHAT-001, 004, 005, 006)
import explain from "../assets/fairy-explain.webp";
import guide from "@/shared/assets/fairy-guide.webp";
import sad from "../assets/fairy-sad.webp";
import think from "../assets/fairy-think.webp";
import "./chat.css";

const POSES = { think, explain, guide, sad };

export default function ChatFairy({ pose }: { pose: keyof typeof POSES }) {
  return (
    <img
      src={POSES[pose]}
      alt=""
      width={64}
      height={76}
      data-pose={pose}
      className="chat-fairy w-14 shrink-0 min-[390px]:w-16"
    />
  );
}

// E-1 프로필 카드: 사진·닉네임 수정 (REQ-USER-009, 명세 7-F PATCH /users/me). 데모 회원은 사진 올리기 대신 안내 (REQ-USER-014)
import { useEffect, useLayoutEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { DemoKakaoNotice } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import type { Me } from "@/shared/api/types";
import fairyFace from "@/shared/assets/fairy-face.png";
import { fetchProfileImage, updateMe } from "../api/profile";

const ALLOWED_IMAGE_TYPES = new Set(["image/jpeg", "image/png"]);
const IMAGE_ERROR_CODES = new Set(["FILE_TOO_LARGE", "UNSUPPORTED_FILE_TYPE", "INVALID_FILE"]);
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const NICKNAME_MIN = 2;
const NICKNAME_MAX = 10;

interface Props {
  profile: Me;
  onUpdated: (updated: Me) => void;
  onStartKakao: () => void;
}

export default function ProfileEditCard({ profile, onUpdated, onStartKakao }: Props) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const photoButton = useRef<HTMLButtonElement>(null);
  const nicknameInput = useRef<HTMLInputElement>(null);
  const saveError = useRef<HTMLParagraphElement>(null);
  const pendingFocus = useRef<"edit" | "photo" | "nickname" | "error" | null>(null);
  const [loadedAvatar, setLoadedAvatar] = useState<{ src: string; objectUrl: string } | null>(null);
  const [editing, setEditing] = useState(false);
  const [nickname, setNickname] = useState(profile.nickname);
  const [pickedFile, setPickedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [removeImage, setRemoveImage] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [nicknameError, setNicknameError] = useState("");
  const [imageError, setImageError] = useState("");

  const profileImageUrl = profile.profile_image_url;
  const avatarUrl =
    profileImageUrl && loadedAvatar?.src === profileImageUrl ? loadedAvatar.objectUrl : null;
  const isDemo = profile.is_demo;

  // 편집 화면이 바뀌거나 저장 중 잠긴 입력이 다시 활성화된 뒤에만 이동한다.
  useLayoutEffect(() => {
    if (saving || !pendingFocus.current) return;
    const targets = {
      edit: editButton.current,
      photo: photoButton.current ?? nicknameInput.current,
      nickname: nicknameInput.current,
      error: saveError.current,
    };
    const target = targets[pendingFocus.current];
    pendingFocus.current = null;
    target?.focus();
  });

  // 저장된 프로필 이미지는 인증 헤더가 필요해 apiBlob()으로 받아 ObjectURL로 표시합니다.
  useEffect(() => {
    if (!profileImageUrl) return;
    const controller = new AbortController();
    let active = true;
    let objectUrl: string | null = null;

    fetchProfileImage(profileImageUrl, controller.signal)
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setLoadedAvatar({ src: profileImageUrl, objectUrl });
      })
      .catch(() => {
        if (active) setLoadedAvatar(null);
      });

    return () => {
      active = false;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [profileImageUrl]);

  // 미리보기 ObjectURL이 바뀌거나 화면을 닫을 때 해제합니다.
  useEffect(() => {
    if (!previewUrl) return;
    return () => URL.revokeObjectURL(previewUrl);
  }, [previewUrl]);

  const updatePickedFile = (file: File | null) => {
    setPickedFile(file);
    setPreviewUrl(file ? URL.createObjectURL(file) : null);
  };

  const clearFeedback = () => {
    setError("");
    setNicknameError("");
    setImageError("");
  };

  const openEdit = () => {
    pendingFocus.current = isDemo ? "nickname" : "photo";
    setNickname(profile.nickname);
    updatePickedFile(null);
    setRemoveImage(false);
    setNotice("");
    clearFeedback();
    setEditing(true);
  };

  const cancelEdit = () => {
    pendingFocus.current = "edit";
    setNickname(profile.nickname);
    updatePickedFile(null);
    setRemoveImage(false);
    clearFeedback();
    setEditing(false);
  };

  // 잘못된 사진을 고른 뒤 닉네임만 저장해도 이전 선택이나 삭제가 반영되지 않게 한다.
  const rejectPhoto = (message: string) => {
    pendingFocus.current = "photo";
    updatePickedFile(null);
    setRemoveImage(false);
    setImageError(message);
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    if (!ALLOWED_IMAGE_TYPES.has(file.type)) {
      rejectPhoto("JPG 또는 PNG 사진만 올릴 수 있어요");
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      rejectPhoto("5MB 이하의 사진만 올릴 수 있어요");
      return;
    }
    setImageError("");
    updatePickedFile(file);
    setRemoveImage(false);
  };

  const handleRemovePhoto = () => {
    pendingFocus.current = "photo";
    updatePickedFile(null);
    setRemoveImage(true);
    setImageError("");
  };

  const trimmed = nickname.trim();
  const nicknameChanged = trimmed !== profile.nickname;
  const hasChanges = nicknameChanged || pickedFile !== null || removeImage;
  const displayUrl = editing ? (previewUrl ?? (removeImage ? null : avatarUrl)) : avatarUrl;
  const hasCurrentPhoto = !removeImage && (pickedFile !== null || profileImageUrl !== null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    clearFeedback();
    setNotice("");

    const len = Array.from(trimmed).length;
    if (nicknameChanged && (len < NICKNAME_MIN || len > NICKNAME_MAX)) {
      setNicknameError("닉네임은 2~10자로 입력해 주세요");
      nicknameInput.current?.focus();
      return;
    }
    if (!hasChanges) {
      cancelEdit();
      return;
    }

    setSaving(true);
    try {
      const updated = await updateMe({
        nickname: nicknameChanged ? trimmed : undefined,
        profileImage: pickedFile,
        removeProfileImage: removeImage && !pickedFile,
      });
      onUpdated(updated);
      if (!updated.profile_image_url) setLoadedAvatar(null);
      updatePickedFile(null);
      setRemoveImage(false);
      pendingFocus.current = "edit";
      setEditing(false);
      setNotice("내 정보를 저장했어요");
    } catch (err) {
      if (err instanceof ApiError && (err.fields?.nickname || err.code === "NICKNAME_ALREADY_EXISTS")) {
        pendingFocus.current = "nickname";
        setNicknameError(err.fields?.nickname ?? err.message);
      } else if (err instanceof ApiError && IMAGE_ERROR_CODES.has(err.code)) {
        rejectPhoto(err.message);
      } else {
        pendingFocus.current = "error";
        setError(err instanceof ApiError ? err.message : "저장하지 못했어요. 잠시 후 다시 시도해 주세요");
      }
    } finally {
      setSaving(false);
    }
  };

  const avatar = displayUrl ? (
    <img
      src={displayUrl}
      alt="내 프로필 사진"
      className="size-16 shrink-0 rounded-full border border-olive-line object-cover"
    />
  ) : (
    <div className="size-16 shrink-0 overflow-hidden rounded-full border border-olive-line bg-leaf-soft" aria-hidden>
      <img src={fairyFace} alt="" className="h-[68px] w-auto max-w-none -translate-x-[6.25px] -translate-y-[1.25px]" />
    </div>
  );

  return (
    <section aria-label="프로필" className="@container">
      <div className="flex items-center gap-4 rounded-t-3xl bg-olive-soft p-4 max-[380px]:gap-2 @max-[19em]:grid @max-[19em]:grid-cols-[auto_minmax(0,1fr)_auto] @max-[19em]:gap-2">
        {avatar}
        <div className="min-w-0 flex-1 @max-[19em]:contents">
          <p className="text-xl font-extrabold text-balance text-olive-ink [overflow-wrap:anywhere]">{profile.nickname}</p>
          <p className="mt-1 text-balance break-keep text-base text-ink-sub @max-[19em]:col-span-full @max-[19em]:row-start-2 @max-[19em]:mt-0">
            {isDemo ? "둘러보기 체험 중" : "카카오 계정으로 로그인 중"}
          </p>
        </div>
        {!editing && (
          <button
            ref={editButton}
            type="button"
            onClick={openEdit}
            className="tap shrink-0 rounded-full bg-white px-4 font-bold text-olive-ink shadow-card hover:bg-leaf-soft max-[359px]:px-2"
          >
            수정
          </button>
        )}
      </div>

      {notice && !editing && (
        <p role="status" className="mx-4 mt-4 rounded-xl bg-leaf-soft px-4 py-2 text-base text-olive">
          {notice}
        </p>
      )}

      {editing && (
        <form onSubmit={(e) => void handleSubmit(e)} className="mx-4 space-y-6 border-b border-line py-4 [&_button]:scroll-mb-[calc(var(--tabs-height,0px)+1rem)]">
          <div>
            <p className="mb-2 text-lg font-bold">프로필 사진</p>
            {isDemo ? (
              <div className="space-y-2">
                <DemoKakaoNotice
                  message="프로필 사진은 카카오로 시작하면 바꿀 수 있어요"
                  onStart={onStartKakao}
                />
                {hasCurrentPhoto && (
                  <button
                    type="button"
                    onClick={handleRemovePhoto}
                    disabled={saving}
                    className="tap w-full rounded-xl border-[1.5px] border-line bg-white px-4 text-base text-ink-sub"
                  >
                    사진 삭제
                  </button>
                )}
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/jpeg,image/png"
                  onChange={handleFileChange}
                  className="hidden"
                />
                <button
                  ref={photoButton}
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  aria-describedby={imageError ? "my-photo-error" : "my-photo-hint"}
                  disabled={saving}
                  className="tap rounded-xl border-[1.5px] border-line bg-white px-4 text-base font-bold text-ink"
                >
                  사진 고르기
                </button>
                {hasCurrentPhoto && (
                  <button
                    type="button"
                    onClick={handleRemovePhoto}
                    disabled={saving}
                    className="tap rounded-xl border-[1.5px] border-line bg-white px-4 text-base text-ink-sub"
                  >
                    사진 삭제
                  </button>
                )}
              </div>
            )}
            {!isDemo && (
              <p id="my-photo-hint" className="mt-2 text-base text-ink-sub">JPG · PNG, 5MB 이하</p>
            )}
            {imageError && (
              <p id="my-photo-error" role="alert" className="mt-2 text-base text-pretty break-keep text-error">
                {imageError}
              </p>
            )}
          </div>

          <div>
            <label htmlFor="my-nickname" className="mb-2 block text-lg font-bold">
              닉네임
            </label>
            <input
              ref={nicknameInput}
              id="my-nickname"
              aria-invalid={!!nicknameError}
              aria-describedby={nicknameError ? "my-nickname-error" : undefined}
              type="text"
              value={nickname}
              onChange={(e) => {
                setNickname(e.target.value);
                if (nicknameError) setNicknameError("");
              }}
              maxLength={10}
              disabled={saving}
              className="tap w-full scroll-mb-40 rounded-2xl border-[1.5px] border-olive-line bg-white px-4 text-lg outline-none focus:border-olive aria-invalid:border-error"
              placeholder="2~10자 입력"
            />
            {nicknameError && (
              <p id="my-nickname-error" role="alert" className="mt-2 text-base text-error">
                {nicknameError}
              </p>
            )}
          </div>

          {error && (
            <p ref={saveError} tabIndex={-1} role="alert" className="rounded-xl bg-error-soft p-4 text-base text-error">
              {error}
            </p>
          )}

          <div className="flex gap-2">
            <button
              type="button"
              onClick={cancelEdit}
              disabled={saving}
              className="tap flex-1 rounded-2xl bg-surface-muted text-lg font-bold text-ink"
            >
              취소
            </button>
            <button
              type="submit"
              disabled={saving || !hasChanges}
              className="tap flex-1 rounded-2xl olive-action text-lg font-bold"
            >
              {saving ? "저장 중…" : "저장"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

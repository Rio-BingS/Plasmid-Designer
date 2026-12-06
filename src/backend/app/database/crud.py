"""
数据库 CRUD 操作
"""

from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime
import uuid

from app.timeutil import utcnow_naive

from .models import (
    ANONYMOUS_OWNER, UserDB, DesignDB, PrimerDB, DesignWarningDB, DesignErrorDB,
    BatchJobDB, BatchDesignDB, VectorDB, VectorFeatureDB,
    SiteSettingsDB, EmailVerificationDB, RevokedTokenDB,
    SequencingAnalysisDB, SequencingScopeMemoryDB,
)


# ==================== 用户 CRUD ====================

def create_user(
    db: Session,
    email: str,
    username: str,
    hashed_password: str,
    is_admin: bool = False,
    email_verified: bool = False
) -> UserDB:
    """创建用户"""
    user = UserDB(
        id=f"user_{uuid.uuid4().hex[:12]}",
        email=email,
        username=username,
        hashed_password=hashed_password,
        is_admin=is_admin,
        email_verified=email_verified
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def get_user_by_email(db: Session, email: str) -> Optional[UserDB]:
    """通过邮箱获取用户"""
    return db.query(UserDB).filter(UserDB.email == email).first()


def get_user_by_id(db: Session, user_id: str) -> Optional[UserDB]:
    """通过 ID 获取用户"""
    return db.query(UserDB).filter(UserDB.id == user_id).first()


def get_users(db: Session, skip: int = 0, limit: int = 100) -> List[UserDB]:
    """获取用户列表"""
    return db.query(UserDB).offset(skip).limit(limit).all()


def update_user(db: Session, user_id: str, **fields) -> Optional[UserDB]:
    """更新用户指定字段（仅允许角色/状态/验证标记/个人功能权限/批量 read
    上限覆盖/密码哈希）。

    禁用账号或更换密码时递增 token_version，该用户已签发的令牌全部失效
    （重新启用后旧令牌也不会复活）
    """
    allowed = {"is_admin", "is_active", "email_verified", "allowed_features", "hashed_password",
               "batch_max_reads_per_group", "batch_max_total_reads"}
    user = get_user_by_id(db, user_id)
    if user is None:
        return None
    revoke_all = (
        ("is_active" in fields and not fields["is_active"] and user.is_active)
        or ("hashed_password" in fields and fields["hashed_password"] != user.hashed_password)
    )
    for k, v in fields.items():
        if k in allowed:
            setattr(user, k, v)
    if revoke_all:
        user.token_version = (user.token_version or 0) + 1
    db.commit()
    db.refresh(user)
    return user


def delete_user(db: Session, user_id: str) -> bool:
    """删除用户（其验证码、吊销令牌、名下设计/批量任务与测序分析/范围记忆随户删除，载体库记录置空保留）

    设计与批量任务不再「置空 user_id 保留」：_ensure_design_access/
    _ensure_batch_access 对无属主记录放行（匿名创建本来就没有属主），
    置空会把已删用户的私密设计/批次变成任何人凭 ID 可读（SM 修复
    2026-11-18）。测序分析记录（含压缩峰图）与范围记忆同样按 owner_id
    随户物理清除（KNOWN_ISSUES #16）。载体库记录是全站共享资源（路由层
    只允许管理员写、无属主校验），user_id 仅是导入者留痕，置空保留不构成泄露。"""
    user = get_user_by_id(db, user_id)
    if user is None:
        return False
    # email_verifications.user_id 不可空，须直接删除；吊销令牌与测序数据同步物理清除
    db.query(EmailVerificationDB).filter(EmailVerificationDB.user_id == user_id).delete()
    db.query(RevokedTokenDB).filter(RevokedTokenDB.user_id == user_id).delete()
    db.query(SequencingAnalysisDB).filter(SequencingAnalysisDB.owner_id == user_id).delete()
    if user_id and user_id != ANONYMOUS_OWNER:
        db.query(SequencingScopeMemoryDB).filter(SequencingScopeMemoryDB.owner_id == user_id).delete()
    # 先删批量任务（ORM 级联 batch_designs 关联行），再删设计（级联
    # 引物/警告/错误）：batch_designs.design_id 外键指向 designs.id，
    # 顺序颠倒会让设计删除撞外键。批量设计在生成时归属任务创建者
    # （batch_routes 把 result.user_id 置为 job.user_id），不会被他户引用
    for job in db.query(BatchJobDB).filter(BatchJobDB.user_id == user_id).all():
        db.delete(job)
    for design in db.query(DesignDB).filter(DesignDB.user_id == user_id).all():
        db.delete(design)
    db.query(VectorDB).filter(VectorDB.user_id == user_id).update({"user_id": None})
    db.delete(user)
    db.commit()
    return True


def count_admins(db: Session) -> int:
    """在任管理员数量（防止把最后一个管理员降级）"""
    return db.query(UserDB).filter(UserDB.is_admin == True, UserDB.is_active == True).count()  # noqa: E712


# ==================== 站点设置 CRUD ====================

SETTINGS_ID = 1


def get_site_settings_row(db: Session) -> SiteSettingsDB:
    """取站点设置单行，不存在则按模型默认值创建"""
    row = db.query(SiteSettingsDB).filter(SiteSettingsDB.id == SETTINGS_ID).first()
    if row is None:
        row = SiteSettingsDB(id=SETTINGS_ID)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def save_site_settings_row(db: Session, row: SiteSettingsDB) -> SiteSettingsDB:
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ==================== 令牌吊销 ====================

def bump_token_version(db: Session, user_id: str) -> None:
    """递增用户令牌版本：作废其全部已签发令牌"""
    user = get_user_by_id(db, user_id)
    if user is not None:
        user.token_version = (user.token_version or 0) + 1
        db.commit()


def prune_revoked_tokens(db: Session, now: Optional[datetime] = None) -> int:
    """删除已过期的黑名单行（令牌过期后验签即拒，无需再记），返回删除行数"""
    now = now or utcnow_naive()
    n = db.query(RevokedTokenDB).filter(RevokedTokenDB.expires_at < now).delete(
        synchronize_session=False)
    db.commit()
    return n


def revoke_token(db: Session, jti: str, expires_at: datetime,
                 user_id: Optional[str] = None) -> None:
    """把令牌 jti 记入黑名单（幂等），顺带清理已过期行"""
    from sqlalchemy.exc import IntegrityError

    prune_revoked_tokens(db)
    if db.get(RevokedTokenDB, jti) is None:
        db.add(RevokedTokenDB(jti=jti, user_id=user_id, expires_at=expires_at))
        try:
            db.commit()
        except IntegrityError:  # 同一令牌并发登出：另一请求已写入
            db.rollback()


def is_token_revoked(db: Session, jti: str) -> bool:
    return db.get(RevokedTokenDB, jti) is not None


# ==================== 邮箱验证码 CRUD ====================

def create_email_verification(
    db: Session,
    user_id: str,
    email: str,
    code_hash: str,
    expires_at: datetime,
    purpose: str = "register"
) -> EmailVerificationDB:
    """写入新验证码，并把该用户旧的同用途验证码作废（同时实现重发时限判断的干净基线）"""
    db.query(EmailVerificationDB).filter(
        EmailVerificationDB.user_id == user_id,
        EmailVerificationDB.purpose == purpose,
        EmailVerificationDB.consumed == False,  # noqa: E712
    ).update({"consumed": True})
    row = EmailVerificationDB(
        user_id=user_id, email=email, code_hash=code_hash,
        purpose=purpose, expires_at=expires_at,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def get_latest_email_verification(db: Session, user_id: str, purpose: str = "register") -> Optional[EmailVerificationDB]:
    """最近一条未消费的验证码（校验时使用）"""
    return db.query(EmailVerificationDB).filter(
        EmailVerificationDB.user_id == user_id,
        EmailVerificationDB.purpose == purpose,
        EmailVerificationDB.consumed == False,  # noqa: E712
    ).order_by(EmailVerificationDB.id.desc()).first()


def get_last_sent_email_verification(db: Session, user_id: str, purpose: str = "register") -> Optional[EmailVerificationDB]:
    """最近发出的一条验证码，不论是否已消费/作废（重发冷却依据）"""
    return db.query(EmailVerificationDB).filter(
        EmailVerificationDB.user_id == user_id,
        EmailVerificationDB.purpose == purpose,
    ).order_by(EmailVerificationDB.id.desc()).first()


def email_verification_stats_since(db: Session, user_id: str, since: datetime,
                                   purpose: str = "register") -> tuple:
    """since 之后该用户发出的验证码条数与校验尝试总数（含已作废的）"""
    from sqlalchemy import func

    count, attempts = db.query(
        func.count(EmailVerificationDB.id),
        func.coalesce(func.sum(EmailVerificationDB.attempts), 0),
    ).filter(
        EmailVerificationDB.user_id == user_id,
        EmailVerificationDB.purpose == purpose,
        EmailVerificationDB.created_at >= since,
    ).one()
    return int(count or 0), int(attempts or 0)


def reserve_email_verification_attempt(db: Session, row: EmailVerificationDB, max_attempts: int) -> bool:
    """原子占用一次校验机会：未消费且尝试次数未满才 +1，返回是否占用成功。

    先占用再比对验证码：并发请求不能在计数更新前挤进超额猜测。"""
    from sqlalchemy import func

    n = db.query(EmailVerificationDB).filter(
        EmailVerificationDB.id == row.id,
        EmailVerificationDB.consumed == False,  # noqa: E712
        func.coalesce(EmailVerificationDB.attempts, 0) < max_attempts,
    ).update(
        {EmailVerificationDB.attempts: func.coalesce(EmailVerificationDB.attempts, 0) + 1},
        synchronize_session=False,
    )
    db.commit()
    db.refresh(row)
    return n == 1


def consume_email_verification(db: Session, row: EmailVerificationDB) -> None:
    row.consumed = True
    db.commit()


# ==================== 设计任务 CRUD ====================

def create_design(
    db: Session,
    input_sequence: str,
    sequence_type: str = "amino_acid",
    sequence_name: str = "insert",
    vector_id: str = "pET-28a",
    cloning_method: str = "gibson",
    user_id: Optional[str] = None,
    id: Optional[str] = None,
    **kwargs
) -> DesignDB:
    """创建设计任务（可指定既有 design_id，供存储层双写复用）"""
    design = DesignDB(
        id=id or f"design_{uuid.uuid4().hex[:12]}",
        user_id=user_id,
        input_sequence=input_sequence,
        sequence_type=sequence_type,
        sequence_name=sequence_name,
        vector_id=vector_id,
        cloning_method=cloning_method,
        **kwargs
    )
    db.add(design)
    db.commit()
    db.refresh(design)
    return design


def get_design(db: Session, design_id: str) -> Optional[DesignDB]:
    """获取设计任务"""
    return db.query(DesignDB).filter(DesignDB.id == design_id).first()


def get_designs_by_user(db: Session, user_id: str, skip: int = 0, limit: int = 50) -> List[DesignDB]:
    """获取用户的设计任务列表"""
    return db.query(DesignDB).filter(DesignDB.user_id == user_id).offset(skip).limit(limit).all()


def update_design(db: Session, design_id: str, **kwargs) -> Optional[DesignDB]:
    """更新设计任务"""
    design = db.query(DesignDB).filter(DesignDB.id == design_id).first()
    if design:
        for key, value in kwargs.items():
            if hasattr(design, key):
                setattr(design, key, value)
        db.commit()
        db.refresh(design)
    return design


def add_primer(
    db: Session,
    design_id: str,
    name: str,
    sequence: str,
    full_sequence: str,
    tm: float,
    gc_content: float,
    length: int,
    overhang: Optional[str] = None,
    notes: Optional[str] = None
) -> PrimerDB:
    """添加引物"""
    primer = PrimerDB(
        design_id=design_id,
        name=name,
        sequence=sequence,
        full_sequence=full_sequence,
        tm=tm,
        gc_content=gc_content,
        length=length,
        overhang=overhang,
        notes=notes
    )
    db.add(primer)
    db.commit()
    db.refresh(primer)
    return primer


def add_warning(db: Session, design_id: str, message: str) -> DesignWarningDB:
    """添加警告"""
    warning = DesignWarningDB(design_id=design_id, message=message)
    db.add(warning)
    db.commit()
    return warning


def add_error(db: Session, design_id: str, message: str) -> DesignErrorDB:
    """添加错误"""
    error = DesignErrorDB(design_id=design_id, message=message)
    db.add(error)
    db.commit()
    return error


# ==================== 批量任务 CRUD ====================

def create_batch_job(db: Session, total: int, user_id: Optional[str] = None, id: Optional[str] = None) -> BatchJobDB:
    """创建批量任务（可指定既有 batch_id，供存储层双写复用）"""
    batch = BatchJobDB(
        id=id or f"batch_{uuid.uuid4().hex[:12]}",
        user_id=user_id,
        total=total
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return batch


def get_batch_job(db: Session, batch_id: str) -> Optional[BatchJobDB]:
    """获取批量任务"""
    return db.query(BatchJobDB).filter(BatchJobDB.id == batch_id).first()


def update_batch_job(db: Session, batch_id: str, **kwargs) -> Optional[BatchJobDB]:
    """更新批量任务"""
    batch = db.query(BatchJobDB).filter(BatchJobDB.id == batch_id).first()
    if batch:
        for key, value in kwargs.items():
            if hasattr(batch, key):
                setattr(batch, key, value)
        db.commit()
        db.refresh(batch)
    return batch


def add_batch_design(db: Session, batch_id: str, design_id: str, sequence_name: Optional[str] = None) -> BatchDesignDB:
    """添加批量任务-设计关联"""
    bd = BatchDesignDB(
        batch_id=batch_id,
        design_id=design_id,
        sequence_name=sequence_name
    )
    db.add(bd)
    db.commit()
    return bd


# ==================== 载体 CRUD ====================

def create_vector(
    db: Session,
    name: str,
    sequence: str,
    user_id: Optional[str] = None,
    source: str = "custom",
    description: Optional[str] = None,
    vector_type: str = "expression"
) -> VectorDB:
    """创建载体"""
    vector = VectorDB(
        id=f"vector_{uuid.uuid4().hex[:12]}",
        user_id=user_id,
        name=name,
        sequence=sequence,
        source=source,
        description=description,
        vector_type=vector_type
    )
    db.add(vector)
    db.commit()
    db.refresh(vector)
    return vector


def get_vector(db: Session, vector_id: str) -> Optional[VectorDB]:
    """获取载体"""
    return db.query(VectorDB).filter(VectorDB.id == vector_id).first()


def get_vectors(db: Session, skip: int = 0, limit: int = 100) -> List[VectorDB]:
    """获取载体列表"""
    return db.query(VectorDB).offset(skip).limit(limit).all()


def delete_vector(db: Session, vector_id: str) -> bool:
    """删除载体"""
    vector = db.query(VectorDB).filter(VectorDB.id == vector_id).first()
    if vector:
        db.delete(vector)
        db.commit()
        return True
    return False


def add_vector_feature(
    db: Session,
    vector_id: str,
    name: str,
    feature_type: str,
    start: int,
    end: int,
    strand: str = "+",
    description: Optional[str] = None
) -> VectorFeatureDB:
    """添加载体特征"""
    feature = VectorFeatureDB(
        vector_id=vector_id,
        name=name,
        feature_type=feature_type,
        start=start,
        end=end,
        strand=strand,
        description=description
    )
    db.add(feature)
    db.commit()
    return feature

"""Validation et sérialisation du suivi d'exploitation."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.models import Consommable, Investissement, TypeConsommable
from apps.catalog.serializers import (
    ConsommableSummarySerializer,
    InvestissementSummarySerializer,
    TypeConsommableSummarySerializer,
)
from apps.organization.serializers import (
    DepartementSummarySerializer,
    EmployeSummarySerializer,
)

from .models import (
    InstallationConsommable,
    LectureSNMP,
    NotificationAlerte,
    ReleveCompteur,
    RetourConsommable,
)

# ---------------------------------------------------------------------------
# Installations
# ---------------------------------------------------------------------------


class InstallationConsommableDetailSerializer(serializers.ModelSerializer):
    """Restitution d'une pose ou d'un retrait de consommable."""

    consommable = ConsommableSummarySerializer(read_only=True)
    investissement = InvestissementSummarySerializer(read_only=True)
    est_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = InstallationConsommable
        fields = [
            "id",
            "consommable",
            "investissement",
            "date_installation",
            "date_retrait",
            "compteur_inv_debut",
            "compteur_inv_fin",
            "est_active",
        ]
        read_only_fields = fields


class InstallationConsommableCreateSerializer(serializers.Serializer):
    """Validation de la pose d'un consommable sur un équipement."""

    consommable_id = serializers.PrimaryKeyRelatedField(
        source="consommable",
        queryset=Consommable.objects.all(),
    )
    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    compteur_inv_debut = serializers.IntegerField(min_value=0)


class RetirerConsommableSerializer(serializers.Serializer):
    """Validation du retrait d'un consommable installé."""

    compteur_inv_fin = serializers.IntegerField(min_value=0)
    date_retrait = serializers.DateTimeField(required=False, allow_null=True)


class InstallerEquipementSerializer(serializers.Serializer):
    """Validation de l'installation SNMP d'un équipement.

    L'installation attribue l'adresse IP statique de l'appareil et configure
    sa supervision SNMP. La communauté est acceptée en écriture uniquement et
    n'est jamais renvoyée au client.
    """

    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    adresse_ip = serializers.IPAddressField(required=False, allow_null=True)
    snmp_actif = serializers.BooleanField(default=True)
    snmp_port = serializers.IntegerField(
        min_value=1, max_value=65535, required=False
    )
    snmp_version = serializers.ChoiceField(
        choices=("v1", "v2c", "v3"), required=False
    )
    snmp_community = serializers.CharField(
        required=False, allow_blank=True, write_only=True, max_length=255
    )
    snmp_oid_compteur = serializers.CharField(
        required=False, allow_blank=True, max_length=128
    )

    def validate(self, attrs: dict) -> dict:
        investissement = attrs["investissement"]
        adresse_ip = attrs.get("adresse_ip")
        snmp_actif = attrs.get("snmp_actif", True)

        if snmp_actif and not adresse_ip:
            raise serializers.ValidationError(
                {
                    "adresse_ip": (
                        "L'adresse IP statique est obligatoire quand la "
                        "supervision SNMP est activée."
                    )
                }
            )

        if adresse_ip:
            doublon = Investissement.objects.filter(
                adresse_ip=adresse_ip
            ).exclude(pk=investissement.pk)
            if doublon.exists():
                raise serializers.ValidationError(
                    {
                        "adresse_ip": (
                            "Cette adresse IP est déjà attribuée à un autre "
                            "équipement."
                        )
                    }
                )

        return attrs


class TesterConnexionSNMPSerializer(serializers.Serializer):
    """Validation d'un test de connectivité SNMP avant ou après installation."""

    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    adresse_ip = serializers.IPAddressField(required=False, allow_null=True)
    snmp_port = serializers.IntegerField(
        min_value=1, max_value=65535, required=False
    )
    snmp_version = serializers.ChoiceField(
        choices=("v1", "v2c", "v3"), required=False
    )
    snmp_community = serializers.CharField(
        required=False, allow_blank=True, write_only=True, max_length=255
    )
    snmp_oid_compteur = serializers.CharField(
        required=False, allow_blank=True, max_length=128
    )


class ResultatTestSNMPSerializer(serializers.Serializer):
    """Restitution du résultat d'un test de connexion SNMP."""

    statut = serializers.CharField(read_only=True)
    message = serializers.CharField(read_only=True)
    duree_ms = serializers.IntegerField(read_only=True)
    compteur = serializers.IntegerField(read_only=True, allow_null=True)
    numero_serie_lu = serializers.CharField(read_only=True)
    sys_descr = serializers.CharField(read_only=True)
    sys_name = serializers.CharField(read_only=True)
    code_erreur = serializers.CharField(read_only=True)
    numero_serie_attendu = serializers.CharField(read_only=True)


# ---------------------------------------------------------------------------
# Relevés de compteurs
# ---------------------------------------------------------------------------


class ReleveCompteurDetailSerializer(serializers.ModelSerializer):
    """Restitution d'un relevé périodique de compteur."""

    investissement = InvestissementSummarySerializer(read_only=True)
    consommation = serializers.IntegerField(read_only=True)
    source_display = serializers.CharField(
        source="get_source_display", read_only=True
    )
    lecture_snmp_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = ReleveCompteur
        fields = [
            "id",
            "investissement",
            "date_debut_periode",
            "date_fin_periode",
            "compteur_debut",
            "compteur_fin",
            "consommation",
            "source",
            "source_display",
            "lecture_snmp_id",
        ]
        read_only_fields = fields


class ReleveCompteurCreateSerializer(serializers.Serializer):
    """Validation d'un relevé périodique de compteur."""

    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    date_debut_periode = serializers.DateField()
    date_fin_periode = serializers.DateField()
    compteur_debut = serializers.IntegerField(min_value=0)
    compteur_fin = serializers.IntegerField(min_value=0)
    lecture_snmp_id = serializers.PrimaryKeyRelatedField(
        source="lecture_snmp",
        queryset=LectureSNMP.objects.all(),
        required=False,
        allow_null=True,
    )

    def validate(self, attrs: dict) -> dict:
        if attrs["date_fin_periode"] < attrs["date_debut_periode"]:
            raise serializers.ValidationError(
                {
                    "date_fin_periode": (
                        "La date de fin doit être postérieure ou égale à la "
                        "date de début."
                    )
                }
            )
        if attrs["compteur_fin"] < attrs["compteur_debut"]:
            raise serializers.ValidationError(
                {
                    "compteur_fin": (
                        "Le compteur de fin doit être supérieur ou égal au "
                        "compteur de début."
                    )
                }
            )
        return attrs


class LectureSNMPDetailSerializer(serializers.ModelSerializer):
    """Trace d'une lecture SNMP, réussie ou non."""

    investissement = InvestissementSummarySerializer(read_only=True)
    statut_display = serializers.CharField(
        source="get_statut_display", read_only=True
    )
    source_display = serializers.CharField(
        source="get_source_display", read_only=True
    )

    class Meta:
        model = LectureSNMP
        fields = [
            "id",
            "investissement",
            "date_lecture",
            "compteur",
            "numero_serie_lu",
            "statut",
            "statut_display",
            "message",
            "code_erreur",
            "numero_serie_attendu",
            "source",
            "source_display",
        ]
        read_only_fields = fields


class LireCompteurSNMPSerializer(serializers.Serializer):
    """Équipement à interroger par SNMP."""

    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )


# ---------------------------------------------------------------------------
# Retours de consommables
# ---------------------------------------------------------------------------
class RetourInstallationActiveSerializer(serializers.Serializer):
    """Installation en cours associée au consommable retourné."""

    id = serializers.IntegerField(read_only=True)
    investissement_id = serializers.IntegerField(read_only=True)
    code_inventaire = serializers.CharField(
        source="investissement.code_inventaire", read_only=True
    )
    designation = serializers.CharField(
        source="investissement.type_investissement.designation", read_only=True
    )
    adresse_ip = serializers.IPAddressField(
        source="investissement.adresse_ip", read_only=True, allow_null=True
    )
    snmp_actif = serializers.BooleanField(
        source="investissement.snmp_actif", read_only=True
    )
    compteur_actuel = serializers.IntegerField(
        source="investissement.compteur_actuel", read_only=True, allow_null=True
    )
    compteur_inv_debut = serializers.IntegerField(read_only=True)


class RetourConsommableDetailSerializer(serializers.ModelSerializer):
    """Restitution d'un dossier de retour et de son diagnostic."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)
    consommable = ConsommableSummarySerializer(read_only=True)
    departement_retour = DepartementSummarySerializer(read_only=True)
    employe_it = EmployeSummarySerializer(read_only=True)
    verdict_diagnostic_display = serializers.CharField(
        source="get_verdict_diagnostic_display", read_only=True
    )
    est_traite = serializers.BooleanField(read_only=True)
    installation_active = serializers.SerializerMethodField()

    class Meta:
        model = RetourConsommable
        fields = [
            "id",
            "type_consommable",
            "consommable",
            "departement_retour",
            "employe_it",
            "date_retour",
            "quantite_retournee",
            "motif_retour",
            "usage_declare_dept",
            "usage_verifie_inv",
            "verdict_diagnostic",
            "verdict_diagnostic_display",
            "commentaire_it",
            "est_traite",
            "installation_active",
        ]
        read_only_fields = fields

    @extend_schema_field(RetourInstallationActiveSerializer)
    def get_installation_active(self, obj: RetourConsommable) -> dict | None:
        if obj.consommable_id is None:
            return None
        prefetched = getattr(
            obj.consommable, "installations_actives_prefetched", None
        )
        if prefetched is not None:
            installation = prefetched[0] if prefetched else None
        else:
            installation = (
                InstallationConsommable.objects.filter(
                    consommable_id=obj.consommable_id,
                    date_retrait__isnull=True,
                )
                .select_related("investissement__type_investissement")
                .order_by("-date_installation", "-id")
                .first()
            )
        if installation is None:
            return None
        return RetourInstallationActiveSerializer(installation).data


class RetourConsommableCreateSerializer(serializers.Serializer):
    """Validation de la déclaration d'un retour par un département."""

    type_consommable_id = serializers.PrimaryKeyRelatedField(
        source="type_consommable",
        queryset=TypeConsommable.objects.all(),
    )
    consommable_id = serializers.PrimaryKeyRelatedField(
        source="consommable",
        queryset=Consommable.objects.all(),
        required=False,
        allow_null=True,
    )
    quantite_retournee = serializers.IntegerField(min_value=1)
    motif_retour = serializers.CharField(max_length=500)
    usage_declare_dept = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )

    def validate(self, attrs: dict) -> dict:
        type_consommable = attrs["type_consommable"]
        consommable = attrs.get("consommable")
        quantite = attrs["quantite_retournee"]

        if type_consommable.est_tracable_unitairement:
            if consommable is None:
                raise serializers.ValidationError(
                    {
                        "consommable_id": (
                            "Une pièce physique précise est obligatoire pour "
                            "un consommable traçable unitairement."
                        )
                    }
                )
            if quantite != 1:
                raise serializers.ValidationError(
                    {
                        "quantite_retournee": (
                            "La quantité retournée d'un consommable traçable "
                            "est toujours 1."
                        )
                    }
                )
            if consommable.type_consommable_id != type_consommable.pk:
                raise serializers.ValidationError(
                    {
                        "consommable_id": (
                            "Le consommable ne correspond pas au type déclaré."
                        )
                    }
                )
        elif consommable is not None:
            raise serializers.ValidationError(
                {
                    "consommable_id": (
                        "Un consommable non traçable ne référence pas de pièce "
                        "physique."
                    )
                }
            )

        return attrs


class RetourDiagnosticSerializer(serializers.Serializer):
    """Validation du verdict technique d'un retour."""

    verdict_diagnostic = serializers.ChoiceField(
        choices=RetourConsommable.VerdictDiagnostic.choices,
        required=False,
        allow_null=True,
    )
    commentaire_it = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    compteur_inv_fin = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )


# ---------------------------------------------------------------------------
# Alertes SNMP (notifications) et corrections
# ---------------------------------------------------------------------------


class NotificationAlerteSerializer(serializers.ModelSerializer):
    """Notification persistée affichée dans la cloche des comptes IT."""

    investissement = InvestissementSummarySerializer(read_only=True)
    type_notification_display = serializers.CharField(
        source="get_type_notification_display", read_only=True
    )
    niveau_display = serializers.CharField(
        source="get_niveau_display", read_only=True
    )
    code_erreur = serializers.SerializerMethodField()
    numero_serie_lu = serializers.SerializerMethodField()
    numero_serie_attendu = serializers.SerializerMethodField()
    adresse_ip = serializers.SerializerMethodField()
    code_inventaire = serializers.SerializerMethodField()
    designation = serializers.SerializerMethodField()
    actions = serializers.SerializerMethodField()

    class Meta:
        model = NotificationAlerte
        fields = [
            "id",
            "investissement",
            "type_notification",
            "type_notification_display",
            "niveau",
            "niveau_display",
            "titre",
            "message",
            "donnees",
            "code_erreur",
            "numero_serie_lu",
            "numero_serie_attendu",
            "adresse_ip",
            "code_inventaire",
            "designation",
            "actions",
            "est_lue",
            "est_resolue",
            "date_resolution",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def _donnees(self, obj) -> dict:
        return obj.donnees if isinstance(obj.donnees, dict) else {}

    def get_code_erreur(self, obj) -> str:
        return str(self._donnees(obj).get("code_erreur") or "")

    def get_numero_serie_lu(self, obj) -> str:
        return str(self._donnees(obj).get("numero_serie_lu") or "")

    def get_numero_serie_attendu(self, obj) -> str:
        return str(self._donnees(obj).get("numero_serie_attendu") or "")

    def get_adresse_ip(self, obj) -> str:
        return str(self._donnees(obj).get("adresse_ip") or "")

    def get_code_inventaire(self, obj) -> str:
        return str(
            self._donnees(obj).get("code_inventaire")
            or getattr(obj.investissement, "code_inventaire", "")
            or ""
        )

    def get_designation(self, obj) -> str:
        designation = self._donnees(obj).get("designation")
        if designation:
            return str(designation)
        type_inv = getattr(obj.investissement, "type_investissement", None)
        return getattr(type_inv, "designation", "") or ""

    def get_actions(self, obj) -> list[dict]:
        return [
            {"code": "corriger_fiche", "libelle": "Corriger la fiche"},
            {"code": "changer_adresse_ip", "libelle": "Changer l'adresse IP"},
        ]


class CorrigerFicheSnmpSerializer(serializers.Serializer):
    """Série à appliquer à la fiche (par défaut la série lue dans l'alerte)."""

    numero_serie = serializers.CharField(
        required=False, allow_blank=True, max_length=100
    )


class ChangerAdresseIpSnmpSerializer(serializers.Serializer):
    """Nouvelle adresse IP SNMP de l'équipement."""

    adresse_ip = serializers.IPAddressField()
